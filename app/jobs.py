"""Background work: one thread that sleeps until something is due.

It does not poll the database. A free Neon database may run about 400 hours a month and only stops
when nobody asks it anything for 5 minutes. A check every 15 seconds would keep it awake all day and
use the allowance up after 17 days, so the live link would die in the middle of January.

    due work: openings that waited for the morning, unfinished TMS writes, reminders, voice calls, NDR polling
    wake()    is called after every customer message, because it can create new due work
"""
import logging
import threading
import time
from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from app import brands, db, outbox, timeline
from app.agent import orchestrator
from app.config import settings
from app.db import IST, utcnow
from app.models import CLOSED_NO_REPLY, OPEN_STATES, WRITING_BACK, Conversation, NdrEvent, Outcome, OutboxItem, Shipment
from app.security import decrypt, tenant_ref
from app.tms import adapter, demo
from app.tms.client import TMSClient, TMSError, record_call_to_db

log = logging.getLogger("jobs")
LONGEST_SLEEP = 6 * 3600.0


def client_for(conv: Conversation) -> TMSClient:
    key = decrypt(conv.tms_key_enc) or settings.tms_api_key
    if not key:
        raise RuntimeError("no TMS api key for this conversation")
    return TMSClient(key, recorder=record_call_to_db, max_retries=2)  # the outbox retries too, so keep each call short


def next_allowed(now: datetime) -> datetime:
    """We don't write to customers at night. -> `now` in the daytime, else the next morning (all in UTC)."""
    local = now + IST.utcoffset(None)
    if settings.day_starts_at <= local.hour < settings.day_ends_at:
        return now
    morning = local.replace(hour=settings.day_starts_at, minute=0, second=0, microsecond=0)
    return (morning if local < morning else morning + timedelta(days=1)) - IST.utcoffset(None)


# --------------------------------------------------------------------------- due work
def _take(s, conv: Conversation, *still_true, **change) -> bool:
    """Change a chat only if nothing has happened to it since we read it. Of several workers, one gets True."""
    won = s.execute(update(Conversation).where(Conversation.id == conv.id, *still_true).values(**change)
                    .execution_options(synchronize_session=False)).rowcount == 1
    s.commit()
    s.refresh(conv)
    return won


def send_openings(s) -> int:
    sent = 0
    for conv in s.execute(select(Conversation).where(Conversation.send_after <= utcnow())).scalars().all():
        if _take(s, conv, Conversation.send_after.is_not(None), send_after=None) and conv.state in OPEN_STATES:
            orchestrator.send_opening(s, conv)
            sent += 1
        s.commit()
    return sent


def _due_writes(now: datetime):
    return or_(and_(OutboxItem.status == "pending", OutboxItem.next_attempt_at <= now),
               and_(OutboxItem.status == "in_flight", OutboxItem.locked_until < now))  # its worker crashed


def finish_writes(s, limit: int = 20) -> int:
    """Carry on with TMS writes that could not be finished while the customer was waiting."""
    due = s.execute(select(OutboxItem.outcome_id).where(_due_writes(utcnow())).distinct().limit(limit)).scalars().all()
    done = 0
    for outcome_id in due:
        outcome = s.get(Outcome, outcome_id)
        conv = s.get(Conversation, outcome.conversation_id)
        lock = orchestrator.conversation_lock(conv.id)
        if not lock.acquire(blocking=False):
            continue  # a request is working on this chat right now and will finish it
        try:
            status = outbox.dispatch_outcome(s, outcome_id, client_for(conv), deadline_s=5)
            s.refresh(conv)
            if status != "pending" and conv.state == WRITING_BACK and outcome.type != "OPTED_OUT":
                orchestrator.finalize(s, conv, s.get(Shipment, conv.shipment_id), outcome, status)
                done += 1
            s.commit()
        except Exception:  # e.g. no TMS key any more: don't try again every second
            log.exception("could not finish the writes of outcome %s", outcome_id)
            s.rollback()
            s.execute(update(OutboxItem).where(OutboxItem.outcome_id == outcome_id, OutboxItem.status == "pending")
                      .values(next_attempt_at=utcnow() + timedelta(minutes=10)))
            s.commit()
        finally:
            lock.release()
    return done


def _silent():
    """Open chats where we spoke last."""
    return and_(Conversation.state.in_(OPEN_STATES), Conversation.mode == "agent", Conversation.last_outbound_at.is_not(None),
                or_(Conversation.last_inbound_at.is_(None), Conversation.last_inbound_at < Conversation.last_outbound_at))


def reminders(s, force: bool = False) -> int:
    """One reminder, then the desk takes over: "We don't spam." _take() checks every condition again, so a customer who answers at
    this very moment, or a second worker, can't cause a wrong or double reminder."""
    now, sent = utcnow(), 0
    if next_allowed(now) > now and not force:
        return 0
    remind_before = now if force else now - timedelta(seconds=settings.reminder_after_seconds)
    close_before = now - timedelta(seconds=settings.close_after_seconds)
    for conv in s.execute(select(Conversation).where(_silent(), Conversation.reminder_count == 0,
                                                     Conversation.last_outbound_at <= remind_before)).scalars().all():
        mine = _take(s, conv, _silent(), Conversation.reminder_count == 0, reminder_count=1)
        if mine and orchestrator.send(s, conv, s.get(Shipment, conv.shipment_id), "reminder"):
            timeline.add(s, conv.shipment_id, conv.id, "REMINDER_SENT")
            sent += 1
        s.commit()
    for conv in s.execute(select(Conversation).where(_silent(), Conversation.reminder_count >= 1,
                                                     Conversation.last_outbound_at <= close_before)).scalars().all():
        if _take(s, conv, _silent(), state=CLOSED_NO_REPLY, needs_attention=True, attention_reason="NO_REPLY"):
            timeline.add(s, conv.shipment_id, conv.id, "CLOSED_NO_REPLY")
        s.commit()
    return sent


def hand_over(s) -> int:
    """New address or online payment, but nobody has agreed on a day. In the TMS such a case stays open, so the desk gets it."""
    count = 0
    for conv in s.execute(select(Conversation).where(Conversation.desk_at <= utcnow())).scalars().all():
        if _take(s, conv, Conversation.desk_at.is_not(None), desk_at=None, needs_attention=True, attention_reason="NO_DAY_AGREED"):
            timeline.add(s, conv.shipment_id, conv.id, "NO_DAY_AGREED")
            count += 1
        s.commit()
    return count


def _not_called():
    return and_(_silent(), Conversation.reminder_count >= 1, Conversation.call_at.is_(None), Conversation.channel == "webchat")


def voice_calls(s) -> int:
    """The reminder got no answer either: call once, if the brand wants that."""
    now, calls = utcnow(), 0
    for conv in s.execute(select(Conversation).where(Conversation.call_status == "ringing",
                                                     Conversation.call_at <= now - orchestrator.RINGS_FOR)).scalars().all():
        if _take(s, conv, Conversation.call_status == "ringing", call_status="missed"):  # the chat page wasn't open
            timeline.add(s, conv.shipment_id, conv.id, "CALL_MISSED")
        s.commit()
    if next_allowed(now) > now:
        return 0
    due = now - timedelta(seconds=settings.call_after_seconds)
    for conv in s.execute(select(Conversation).where(_not_called(), Conversation.last_outbound_at <= due)).scalars().all():
        allowed = brands.get_config(s, conv.brand_id)["voice_call"] and not orchestrator.is_opted_out(s, s.get(Shipment, conv.shipment_id))
        if _take(s, conv, _not_called(), call_at=now, call_status=None if allowed else "off") and allowed:
            orchestrator.ring(s, conv)
            calls += 1
        s.commit()
    return calls


# --------------------------------------------------------------------------- new failed deliveries
def ingest_event(s, api_key: str, ev: dict, client: TMSClient | None = None) -> bool:
    """Open one chat per NDR event, once. Used by the webhook and by polling. -> was it new?"""
    ref = tenant_ref(api_key)
    if s.scalar(select(Conversation.id).where(Conversation.dedupe_key == f"{ref}:{ev['event_id']}")):
        return False
    s.commit()
    raw = adapter.get_shipment(client or TMSClient(api_key, recorder=record_call_to_db), ev["awb"])  # opted out in the meantime?
    shipment = adapter.normalize_shipment(raw, ev)
    now = utcnow()
    wait_until = now if demo.is_demo(api_key) else next_allowed(now)  # a demo parcel wakes nobody up
    try:
        conv, _ = orchestrator.start_conversation(s, tenant_ref=ref, tms_key=api_key, shipment=shipment, event=ev,
                                                  send_after=wait_until if wait_until > now else None)
        return conv is not None
    except IntegrityError:  # the same event arrived twice at the same moment, and the other one was faster
        s.rollback()
        return False


def poll_ndr_events(s, api_key: str | None = None) -> int | None:
    """Open a chat for every NDR event we haven't seen. -> how many were new, None = never poll again"""
    api_key = api_key or demo.console_key()
    if not api_key:
        return None
    ref, seen = tenant_ref(api_key), select(func.count()).select_from(NdrEvent)
    limit = demo.CHATS if demo.is_demo(api_key) else settings.poll_max_total
    room = limit - s.scalar(seen.where(NdrEvent.tenant_ref == ref)) if limit else 10_000
    if room <= 0:
        return None
    known = lambda event_ids: set(s.scalars(select(NdrEvent.event_id).where(NdrEvent.tenant_ref == ref, NdrEvent.event_id.in_(event_ids))))
    created, client = 0, TMSClient(api_key, recorder=record_call_to_db)
    try:
        # the oldest first: if we are interrupted, the next round finds the rest at the end of the list
        for ev in adapter.new_ndr_events(client, known, limit=room):
            created += ingest_event(s, api_key, ev, client)
    except TMSError as e:
        log.warning("polling stopped early: %s", e)
    return created


def connect_webhook() -> None:
    """Tell the TMS where to report new failed deliveries. It sends no header we could check, so the secret is in the address."""
    if settings.tms_api_key and settings.webhook_secret and settings.public_base_url.startswith("https"):
        url = f"{settings.public_base_url}/api/webhooks/ndr?secret={settings.webhook_secret}"
        try:
            adapter.register_webhook(TMSClient(settings.tms_api_key, recorder=record_call_to_db), url)
        except TMSError as e:
            log.warning("the webhook is not connected, polling has to do: %s", e)


# --------------------------------------------------------------------------- the thread
_bell = threading.Event()
_next_poll = [0.0]  # monotonic time; infinity = never again


def wake() -> None:
    """Something changed: let the scheduler work out again when it has to get up."""
    _bell.set()


def tick(force_reminders: bool = False, poll_now: bool = False) -> dict:
    """Do everything that is due now. The console can call it too."""
    with db.SessionLocal() as s:
        result = {"openings_sent": send_openings(s), "writes_finished": finish_writes(s), "reminders_sent": reminders(s, force_reminders),
                  "calls_started": voice_calls(s), "for_the_desk": hand_over(s)}
        if settings.poll_enabled and (poll_now or time.monotonic() >= _next_poll[0]):
            new = poll_ndr_events(s)
            result["ndr_events_new"] = new or 0
            _next_poll[0] = float("inf") if new is None else time.monotonic() + settings.poll_interval
        return result


def seconds_until_due(s) -> float:
    """When is the next piece of work due? This is the scheduler's alarm clock."""
    now = utcnow()
    first = [
        s.scalar(select(func.min(Conversation.send_after))),
        s.scalar(select(func.min(Conversation.desk_at))),
        s.scalar(select(func.min(OutboxItem.next_attempt_at)).where(OutboxItem.status == "pending")),
        s.scalar(select(func.min(OutboxItem.locked_until)).where(OutboxItem.status == "in_flight")),
    ]
    if ringing_since := s.scalar(select(func.min(Conversation.call_at)).where(Conversation.call_status == "ringing")):
        first.append(ringing_since + orchestrator.RINGS_FOR)
    for count, seconds in ((Conversation.reminder_count == 0, settings.reminder_after_seconds), (_not_called(), settings.call_after_seconds),
                           (Conversation.reminder_count >= 1, settings.close_after_seconds)):
        oldest = s.scalar(select(func.min(Conversation.last_outbound_at)).where(_silent(), count))
        if oldest:
            first.append(next_allowed(max(now, oldest + timedelta(seconds=seconds))))
    waits = [(t - now).total_seconds() for t in first if t]
    if settings.poll_enabled:
        waits.append(_next_poll[0] - time.monotonic())
    return min(max(min(waits, default=LONGEST_SLEEP), 1.0), LONGEST_SLEEP)


class Scheduler(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True, name="scheduler")
        self.stopping = False

    def run(self):
        connect_webhook()
        while not self.stopping:
            try:
                tick()
                with db.SessionLocal() as s:
                    wait = seconds_until_due(s)
            except Exception:
                log.exception("scheduler: this round failed")
                wait = 60.0
            _bell.wait(wait)
            _bell.clear()

    def stop(self):
        self.stopping = True
        wake()
