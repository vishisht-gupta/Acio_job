"""Write to the TMS exactly once, even when the TMS loses its own answers.

The problem: we ask for a reschedule, the TMS does it, and the answer never arrives. Sending it
again would reschedule twice. Giving up would leave the customer waiting.

1. The customer's YES stores the wanted writes here, in the SAME transaction as the outcome.
2. A worker must CLAIM a row before it sends. One UPDATE decides who wins, so two workers can never
   send the same row. A claim runs out after 3 minutes, so a crash can't block the row for ever.
3. No clear answer? Wait a moment and look at the shipment (adapter.is_applied):
       the change is there  -> confirmed, nothing is sent again
       it is not            -> send again with the SAME idempotency key. The TMS does nothing for a key it knows.
                               5 sends at most: it may be showing us an old copy of the shipment. Then a person checks
4. The customer's newest decision wins: older writes that are still waiting are dropped. An opt-out is different:
   it goes out after everything that was agreed before, because the TMS refuses all writes after it.
"""
import logging
import time
from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from app import timeline
from app.db import utcnow
from app.models import SUPERSEDED, WRITING_BACK, Conversation, Outcome, OutboxItem, Shipment
from app.security import sha
from app.tms import adapter
from app.tms.client import AmbiguousWrite, TMSClient, TMSError, TMSPermanentError, backoff_delay, json_dumps_canonical

log = logging.getLogger("outbox")

CLAIM_FOR = timedelta(minutes=3)            # much longer than the slowest send (deadline + 10 s HTTP timeout)
MAX_SENDS = 5
SETTLE_S = 2.0                              # x number of sends: time for the TMS to show a write before we doubt it
GIVE_UP_AFTER = timedelta(hours=6)          # an outage must not fail a write quickly
SNAPSHOT_MAX_AGE = timedelta(minutes=10)
DONE = ("confirmed", "failed", "superseded")


def idempotency_key(tenant_ref: str, awb: str, conversation_id: str, version: int, action: str, payload: dict) -> str:
    """Same decision -> same key. A changed decision (new version) -> new key."""
    return sha("|".join([tenant_ref, awb, conversation_id, f"v{version}", action, json_dumps_canonical(payload)]))[:48]


# --------------------------------------------------------------------------- queue
def enqueue(s: Session, conv: Conversation, outcome: Outcome, actions: list[tuple[str, dict]]) -> None:
    """Store the wanted writes. The caller commits them together with the outcome."""
    if outcome.type != "OPTED_OUT":
        _drop_older(s, conv, outcome)
    for seq, (action, payload) in enumerate(actions):
        key = idempotency_key(conv.tenant_ref, conv.awb, conv.id, outcome.version, action, payload)
        s.add(OutboxItem(outcome_id=outcome.id, conversation_id=conv.id, tenant_ref=conv.tenant_ref, awb=conv.awb,
                         seq=seq, action=action, payload=payload, idempotency_key=key, status="pending"))
        timeline.add(s, conv.shipment_id, conv.id, "TMS_WRITE_QUEUED", action=action, idempotency_key=key)
    s.flush()


def _same_parcel(item) -> tuple:
    return OutboxItem.tenant_ref == item.tenant_ref, OutboxItem.awb == item.awb


def _drop_older(s: Session, conv: Conversation, outcome: Outcome) -> None:
    """An older write for this parcel that is still waiting must not overwrite the new decision later.
    One that is being sent right now is left alone: dispatch_item waits until it is finished."""
    waiting = select(OutboxItem).where(*_same_parcel(conv), OutboxItem.outcome_id < outcome.id, OutboxItem.status == "pending",
                                       OutboxItem.action != "opt_out")
    for item in s.execute(waiting).scalars().all():
        _supersede(s, item, "pending")


def _supersede(s: Session, item: OutboxItem, expected: str) -> None:
    dropped = s.execute(update(OutboxItem).where(OutboxItem.id == item.id, OutboxItem.status == expected)
                        .values(status="superseded").execution_options(synchronize_session=False)).rowcount
    if not dropped:
        return
    old_conv = s.get(Conversation, item.conversation_id)
    timeline.add(s, old_conv.shipment_id, old_conv.id, "TMS_WRITE_SUPERSEDED", action=item.action)
    newer = s.scalar(select(func.count()).select_from(Outcome).where(Outcome.conversation_id == old_conv.id, Outcome.id > item.outcome_id))
    if old_conv.state == WRITING_BACK and not newer:  # the new decision was made in another chat
        old_conv.state = SUPERSEDED


# --------------------------------------------------------------------------- claim
def _claim(s: Session, item: OutboxItem) -> bool:
    """Only one worker gets the row: the database runs the check and the change as one step."""
    now = utcnow()
    won = s.execute(update(OutboxItem).where(
        OutboxItem.id == item.id,
        or_(OutboxItem.status == "pending", and_(OutboxItem.status == "in_flight", OutboxItem.locked_until < now)),
    ).values(status="in_flight", locked_until=now + CLAIM_FOR, attempts=OutboxItem.attempts + 1)
        .execution_options(synchronize_session=False)).rowcount == 1
    s.commit()
    s.refresh(item)
    return won


def _count_send(s: Session, item: OutboxItem) -> bool:
    """Right before the POST: is the claim still ours? Counts the send in the same step, BEFORE it goes out,
    so after a crash we know that a write may be on its way."""
    ours = s.execute(update(OutboxItem).where(
        OutboxItem.id == item.id, OutboxItem.status == "in_flight", OutboxItem.locked_until == item.locked_until,
    ).values(sends=OutboxItem.sends + 1, locked_until=utcnow() + CLAIM_FOR)
        .execution_options(synchronize_session=False)).rowcount == 1
    s.commit()
    s.refresh(item)
    s.commit()  # no open transaction while we wait for the TMS
    return ours


# --------------------------------------------------------------------------- endings
def _confirm(s: Session, item: OutboxItem, conv: Conversation, how: str) -> None:
    item.status, item.confirmed_at, item.last_error = "confirmed", utcnow(), None
    timeline.add(s, conv.shipment_id, conv.id, "TMS_WRITE_CONFIRMED", action=item.action, via=how, sends=item.sends)


def _fail(s: Session, item: OutboxItem, conv: Conversation, error: str) -> None:
    item.status, item.last_error = "failed", error
    conv.needs_attention, conv.attention_reason = True, "TMS_WRITE_FAILED"
    timeline.add(s, conv.shipment_id, conv.id, "TMS_WRITE_FAILED", action=item.action, error=error)


def _try_later(s: Session, item: OutboxItem, conv: Conversation, error: str, wait: float | None = None) -> None:
    if utcnow() - item.created_at > GIVE_UP_AFTER:
        return _fail(s, item, conv, error)
    delay = wait if wait is not None else max(0.5, backoff_delay(item.attempts, cap=60))
    item.status, item.last_error, item.next_attempt_at = "pending", error, utcnow() + timedelta(seconds=delay)


# --------------------------------------------------------------------------- dispatch
def _snapshot(s: Session, item: OutboxItem, conv: Conversation, client: TMSClient) -> dict:
    """The shipment before we touch it. The copy from the start of the chat will do if it is fresh
    and we haven't written to this parcel since. That saves one of our 30 requests a minute."""
    shp = s.get(Shipment, conv.shipment_id)
    fresh = shp.fetched_at and utcnow() - shp.fetched_at < SNAPSHOT_MAX_AGE
    if fresh:
        fresh = not s.scalar(select(func.count()).select_from(OutboxItem).where(
            *_same_parcel(item), OutboxItem.sends > 0,
            or_(OutboxItem.confirmed_at.is_(None), OutboxItem.confirmed_at > shp.fetched_at)))
    s.commit()
    if fresh:
        return shp.raw
    return _remember(s, conv, adapter.get_shipment(client, item.awb))


def _remember(s: Session, conv: Conversation, raw: dict) -> dict:
    """Keep the shipment as the TMS shows it now: the snapshot for the next write, and the payment link for the customer."""
    shp = s.get(Shipment, conv.shipment_id)
    shp.raw, shp.fetched_at = {**(shp.raw or {}), **raw}, utcnow()
    shp.payment_mode = shp.raw.get("payment_mode") or shp.payment_mode
    return shp.raw


def _attempt(s: Session, item: OutboxItem, conv: Conversation, client: TMSClient) -> None:
    if item.sends == 0:
        raw = _snapshot(s, item, conv, client)
        if adapter.is_applied(item.action, item.payload, raw):
            return _confirm(s, item, conv, "already_in_tms")  # e.g. the same slot was agreed in an earlier chat
    else:  # an earlier send had no clear answer, or we crashed right after it: look before sending again
        s.commit()
        raw = adapter.get_shipment(client, item.awb)
        applied = adapter.is_applied(item.action, item.payload, raw)
        timeline.add(s, conv.shipment_id, conv.id, "TMS_READBACK", action=item.action, result="applied" if applied else "unchanged")
        if applied:
            _remember(s, conv, raw)
            return _confirm(s, item, conv, "readback")
        if item.sends >= MAX_SENDS:
            return _fail(s, item, conv, f"Sent {item.sends} times and the shipment never showed it. Please check it in the TMS.")

    if not _count_send(s, item):
        return  # we were too slow and another worker took over
    timeline.add(s, conv.shipment_id, conv.id, "TMS_WRITE_SENT", action=item.action, send=item.sends)
    try:
        answer = adapter.write_action(client, item.action, item.awb, item.payload, item.idempotency_key)
        _confirm(s, item, conv, "response")
        _remember(s, conv, answer)
    except AmbiguousWrite as e:
        timeline.add(s, conv.shipment_id, conv.id, "TMS_WRITE_AMBIGUOUS", action=item.action, error=str(e))
        _try_later(s, item, conv, str(e), SETTLE_S * item.sends)  # the next round looks before it sends anything
    except TMSPermanentError as e:
        _fail(s, item, conv, str(e))
    except TMSError as e:  # rate limited or circuit open: the TMS never processed it, so it doesn't count
        item.sends -= 1
        _try_later(s, item, conv, str(e), e.retry_after)


def _agreed_before(s: Session, opt_out: OutboxItem) -> datetime | None:
    """Is something that was agreed before the STOP not in the TMS yet? -> when it is tried next. The TMS would refuse it after the opt-out."""
    return s.scalar(select(func.max(OutboxItem.next_attempt_at)).where(
        *_same_parcel(opt_out), OutboxItem.outcome_id < opt_out.outcome_id, OutboxItem.status.in_(["pending", "in_flight"])))


def dispatch_item(s: Session, item: OutboxItem, client: TMSClient) -> str:
    """One try to get this write into the TMS. Returns the new status."""
    if item.status in DONE:
        return item.status
    if item.action == "opt_out" and (after := _agreed_before(s, item)):
        item.next_attempt_at = max(after, utcnow()) + timedelta(seconds=1)
        s.commit()
        return "pending"
    others = lambda *where: s.scalar(select(func.count()).select_from(OutboxItem).where(*_same_parcel(item), OutboxItem.id != item.id, *where))
    busy = others(OutboxItem.status == "in_flight", OutboxItem.locked_until > utcnow())  # one write at a time per parcel
    if busy or not _claim(s, item):
        s.commit()
        return item.status if item.status in DONE else "pending"
    if others(OutboxItem.outcome_id > item.outcome_id, OutboxItem.action != "opt_out"):  # its worker died, and the customer has decided again since
        _supersede(s, item, "in_flight")
        s.commit()
        s.refresh(item)
        return item.status
    conv = s.get(Conversation, item.conversation_id)
    try:
        _attempt(s, item, conv, client)
    except TMSPermanentError as e:  # e.g. the shipment no longer exists
        _fail(s, item, conv, str(e))
    except TMSError as e:  # a read failed: the TMS is down, nothing was decided
        _try_later(s, item, conv, str(e), e.retry_after)
    s.commit()
    return item.status


def items_for_outcome(s: Session, outcome_id: int) -> list[OutboxItem]:
    return list(s.execute(select(OutboxItem).where(OutboxItem.outcome_id == outcome_id).order_by(OutboxItem.seq)
                          .execution_options(populate_existing=True)).scalars())


def outcome_status(items: list[OutboxItem]) -> str:
    for status in ("failed", "superseded"):
        if any(i.status == status for i in items):
            return status
    return "confirmed" if items and all(i.status == "confirmed" for i in items) else "pending"


def dispatch_outcome(s: Session, outcome_id: int, client: TMSClient, deadline_s: float = 20.0) -> str:
    """Send all writes of one outcome in order (the address before the new date), until done or out of time.
    -> confirmed | failed | superseded | pending (the scheduler carries on)"""
    start, slept = time.monotonic(), 0.0
    client.give_up_at = start + deadline_s + 1
    while True:
        for item in items_for_outcome(s, outcome_id):
            if dispatch_item(s, item, client) != "confirmed":
                break  # later writes wait for this one
        items = items_for_outcome(s, outcome_id)
        status = outcome_status(items)
        s.commit()
        if status != "pending":
            return status
        waits = [(i.next_attempt_at - utcnow()).total_seconds() for i in items if i.status != "confirmed"]
        pause = min(max(waits[0], 0.2), 30.0)
        if max(time.monotonic() - start, slept) + pause > deadline_s:
            return "pending"
        client.sleep(pause)
        slept += pause
