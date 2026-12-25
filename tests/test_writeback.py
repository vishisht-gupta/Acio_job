"""M2 + M4: every decision reaches the TMS exactly once, whatever the TMS does with its answers."""
import random
import threading
import time
from collections import Counter
from datetime import timedelta

import pytest

from app import db, jobs, outbox
from app.agent import orchestrator
from app.config import settings
from app.db import utcnow
from app.models import Conversation, Outcome, OutboxItem, Shipment
from app.tms import adapter
from app.tms.client import TMSClient
from mock_tms import app as mock
from tests.helpers import chat, conv, day, due_now, events, items, say, set_items, start, tms_down, tms_up, writes

UNREACHABLE = [f"DLV{100000 + i}" for i in range(0, 40, 4)]


def agree(c, awb, key, slot="tomorrow evening"):
    return chat(c, awb, key, slot, "yes")


# ------------------------------------------------------------------ lost answers
def test_lost_answer_is_found_by_reading_the_shipment(app_client, tms_key):
    mock.CHAOS["lost_response_rate"] = 1.0  # every write works, no answer ever arrives
    cid, reply = agree(app_client, "DLV100000", tms_key)
    assert reply.startswith(("Done", "Ho gaya"))
    assert len(writes(tms_key)) == 1 and conv(cid).state == "RESOLVED"
    assert "TMS_WRITE_AMBIGUOUS" in events(cid)


def test_lost_answers_on_address_and_new_date(app_client, tms_key):
    mock.CHAOS["lost_response_rate"] = 1.0
    cid, _ = chat(app_client, "DLV100001", tms_key, "Flat 9, Lake Road, Adyar, Chennai 600020 near Ganesh temple, come tomorrow evening", "yes")
    assert [w["action"] for w in writes(tms_key)] == ["address_update", "reattempt"]  # once each, in this order
    assert conv(cid).state == "RESOLVED"


def test_address_fix_costs_five_tms_calls(app_client, tms_key):
    """30 calls a minute is not much. Start: shipment + event. Then: serviceability, address, new date."""
    from app.models import TmsCall
    chat(app_client, "DLV100001", tms_key, "Flat 9, Lake Road, Adyar, Chennai 600020 near Ganesh temple", "yes", "yes")
    assert len(writes(tms_key)) == 2
    with db.SessionLocal() as s:
        assert s.query(TmsCall).count() == 5


def test_tms_that_shows_an_old_copy(app_client, tms_key):
    """A cache in front of the TMS, or a slow replica: the shipment never shows our write. We send the same key
    every time, so a TMS that honours it still has one reschedule, and we stop after 5 sends either way."""
    mock.CHAOS.update(hide_writes=True, honour_keys=True, lost_response_rate=1.0)
    cid, _ = agree(app_client, "DLV100000", tms_key)
    for _ in range(9):
        due_now(cid), jobs.tick()
    assert len(writes(tms_key)) == 1
    assert items(cid)[0].sends == outbox.MAX_SENDS and conv(cid).needs_attention  # then a person checks


# ------------------------------------------------------------------ two workers, two chats
def test_two_workers_never_send_the_same_write(app_client, tms_key, monkeypatch):
    monkeypatch.setattr(settings, "eval_patience", 0)
    for awb in UNREACHABLE:
        cid, _ = start(app_client, awb, tms_key)
        say(app_client, cid, "tomorrow evening")
        tms_down()
        say(app_client, cid, "yes")
        tms_up(), due_now(cid)
        outcome_id = items(cid)[0].outcome_id
        gate = threading.Barrier(2)

        def worker():
            with db.SessionLocal() as s:
                client = jobs.client_for(s.get(Conversation, cid))
                gate.wait()
                outbox.dispatch_outcome(s, outcome_id, client, deadline_s=3)
        threads = [threading.Thread(target=worker) for _ in range(2)]
        [t.start() for t in threads], [t.join() for t in threads]
        assert len(writes(tms_key, awb)) == 1
        assert items(cid)[0].status == "confirmed"


def test_second_worker_arrives_during_a_slow_write(app_client, tms_key):
    """The dangerous moment: the first worker has sent the write, but the TMS hasn't applied it yet. A second
    worker that looked at the shipment now would see nothing and send it again."""
    cid = _stuck(app_client, tms_key, "DLV100008")
    mock.CHAOS["write_delay"] = 0.5
    outcome_id = items(cid)[0].outcome_id

    def worker():
        with db.SessionLocal() as s:
            outbox.dispatch_outcome(s, outcome_id, jobs.client_for(s.get(Conversation, cid)), deadline_s=0)
    first = threading.Thread(target=worker)
    first.start()
    time.sleep(0.25)
    worker()
    first.join()
    assert len(writes(tms_key)) == 1 and items(cid)[0].status == "confirmed"


def test_only_one_worker_tells_the_customer(app_client, tms_key):
    cid, _ = agree(app_client, "DLV100000", tms_key)
    told = events(cid).count("MSG_OUT")
    with db.SessionLocal() as s:
        c = s.get(Conversation, cid)
        outcome = s.query(Outcome).filter_by(conversation_id=cid).one()
        assert orchestrator.finalize(s, c, s.get(Shipment, c.shipment_id), outcome, "confirmed") == []
    assert events(cid).count("MSG_OUT") == told


def test_same_slot_agreed_in_two_chats_is_written_once(app_client, tms_key):
    first, _ = agree(app_client, "DLV100004", tms_key)
    second, reply = agree(app_client, "DLV100004", tms_key)
    assert len(writes(tms_key)) == 1
    assert conv(second).state == "RESOLVED" and reply  # the second customer still gets a clear answer


def test_newest_decision_wins(app_client, tms_key, monkeypatch):
    """An old write that got stuck must not overwrite what the customer decided later."""
    monkeypatch.setattr(settings, "eval_patience", 0)
    old, _ = start(app_client, "DLV100004", tms_key)
    say(app_client, old, "tomorrow morning")
    tms_down()
    say(app_client, old, "yes")
    tms_up()
    new, _ = agree(app_client, "DLV100004", tms_key, "day after tomorrow evening")
    assert items(old)[0].status == "superseded"  # at once, so ops don't see two open changes for one parcel
    due_now(old), jobs.tick()
    assert [w["body"]["date"] for w in writes(tms_key)] == [day(2).isoformat()]
    assert items(old)[0].status == "superseded" and conv(old).state == "SUPERSEDED"


# ------------------------------------------------------------------ crashes and outages
def _stuck(app_client, tms_key, awb):
    """A write whose worker died: claimed, and the claim has run out."""
    patience, settings.eval_patience = settings.eval_patience, 0
    cid, _ = start(app_client, awb, tms_key)
    say(app_client, cid, "tomorrow evening")
    tms_down()
    say(app_client, cid, "yes")
    tms_up()
    settings.eval_patience = patience
    set_items(cid, status="in_flight", locked_until=utcnow() - timedelta(seconds=1))
    return cid


def test_crash_after_the_write_landed_does_not_send_again(app_client, tms_key):
    cid = _stuck(app_client, tms_key, "DLV100008")
    p = items(cid)[0].payload
    adapter.write_action(TMSClient(tms_key), "reattempt", "DLV100008", p, "the lost one")
    assert jobs.tick()["writes_finished"] == 1
    assert len(writes(tms_key)) == 1 and conv(cid).state == "RESOLVED"


def test_crash_before_the_write_left_sends_it_once(app_client, tms_key):
    cid = _stuck(app_client, tms_key, "DLV100008")
    jobs.tick(), jobs.tick()
    assert len(writes(tms_key)) == 1 and conv(cid).state == "RESOLVED"


def test_live_claim_is_respected(app_client, tms_key):
    cid = _stuck(app_client, tms_key, "DLV100008")
    set_items(cid, locked_until=utcnow() + timedelta(minutes=2))  # that worker is still alive
    jobs.tick()
    assert writes(tms_key) == []


def test_new_decision_while_the_old_one_is_being_sent(app_client, tms_key, monkeypatch):
    """The new write waits for the old one. If the old worker has died, its write is dropped: it must not arrive last."""
    old = _stuck(app_client, tms_key, "DLV100008")
    set_items(old, locked_until=utcnow() + timedelta(minutes=2))  # that worker is still busy
    monkeypatch.setattr(settings, "eval_patience", 0)
    new, _ = agree(app_client, "DLV100008", tms_key, "day after tomorrow morning")
    assert writes(tms_key) == [] and items(new)[0].status == "pending"
    set_items(old, locked_until=utcnow() - timedelta(seconds=1))
    for _ in range(3):
        due_now(new), jobs.tick()
    assert [w["body"]["date"] for w in writes(tms_key)] == [day(2).isoformat()]
    assert items(old)[0].status == "superseded" and conv(old).state == "SUPERSEDED" and conv(new).state == "RESOLVED"


def test_outage_the_customer_hears_twice_not_more(app_client, tms_key):
    cid, _ = start(app_client, "DLV100000", tms_key)
    say(app_client, cid, "kal shaam")
    tms_down()
    waiting = say(app_client, cid, "haan")
    assert len(waiting) == 1 and "note kar liya" in waiting[0]
    due_now(cid), jobs.tick()  # still down
    tms_up()
    for _ in range(3):
        due_now(cid), jobs.tick()
    assert len(writes(tms_key)) == 1
    assert events(cid).count("RESOLVED") == 1 and conv(cid).state == "RESOLVED"


def test_chaos_every_parcel_gets_exactly_one_reschedule(app_client, tms_key):
    random.seed(11)
    mock.CHAOS.update(error_rate=0.4, lost_response_rate=0.4)
    from app.tms.client import reset_breakers
    cids = []
    for awb in UNREACHABLE:
        while (r := app_client.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": tms_key})).status_code != 200:
            reset_breakers()
        cids.append(r.json()["conversation_id"])
        say(app_client, cids[-1], "tomorrow evening")
        say(app_client, cids[-1], "yes")
    for _ in range(40):
        reset_breakers()
        [due_now(c) for c in cids]
        jobs.tick()
    assert Counter(w["awb"] for w in writes(tms_key)) == {awb: 1 for awb in UNREACHABLE}
    assert all(conv(c).state == "RESOLVED" for c in cids)


# ------------------------------------------------------------------ refusals and changes
def test_refused_write_goes_to_a_person_and_can_come_back(app_client, tms_key, monkeypatch):
    monkeypatch.setattr(adapter, "build_write", lambda a, awb, p: (f"/v1/shipments/{awb}/reattempt", {}))  # -> 422
    cid, reply = agree(app_client, "DLV100000", tms_key)
    assert "team" in reply and conv(cid).mode == "human" and conv(cid).needs_attention
    assert "BAD_SLOT" in items(cid)[0].last_error and items(cid)[0].sends == 1  # asking again would not help


def test_change_after_done_is_a_new_decision_with_a_new_key(app_client, tms_key):
    cid, _ = agree(app_client, "DLV100004", tms_key, "tomorrow morning")
    assert "evening" in "".join(say(app_client, cid, "actually make it evening"))
    say(app_client, cid, "yes")
    first, second = writes(tms_key)
    assert (first["body"]["slot"], second["body"]["slot"]) == ("morning", "evening")
    assert first["idempotency_key"] != second["idempotency_key"]


def test_yes_twice_writes_once(app_client, tms_key):
    cid, _ = agree(app_client, "DLV100004", tms_key)
    say(app_client, cid, "yes")
    assert len(writes(tms_key)) == 1


def test_idempotency_key():
    key = lambda version, payload: outbox.idempotency_key("t", "A", "c", version, "reattempt", payload)
    assert key(1, {"date": "2026-12-22", "window": "evening"}) == key(1, {"window": "evening", "date": "2026-12-22"})
    assert key(1, {"date": "2026-12-22"}) != key(2, {"date": "2026-12-22"})


# ------------------------------------------------------------------ does the shipment show our change?
@pytest.mark.parametrize("action, payload", [
    ("reattempt", {"date": "2026-12-24", "window": "evening", "note": "Customer asks: please call before coming."}),
    ("address_update", {"address_line": "Flat 9, Lake Road", "pincode": "600020", "city": None, "landmark": None}),
    ("address_update", {"address_line": "Flat 9, Lake Road", "pincode": "600020", "city": "Chennai", "landmark": "Ganesh temple"}),
    ("prepaid_switch", {}), ("rto", {"reason": "Customer does not want it"}), ("opt_out", {})])
def test_every_write_can_be_seen_afterwards(tms_key, action, payload):
    client = TMSClient(tms_key)
    assert not adapter.is_applied(action, payload, adapter.get_shipment(client, "DLV100001"))
    answer = adapter.write_action(client, action, "DLV100001", payload, "k1")
    assert adapter.is_applied(action, payload, answer) and adapter.is_applied(action, payload, adapter.get_shipment(client, "DLV100001"))


def test_another_change_is_not_ours(tms_key):
    client = TMSClient(tms_key)
    adapter.write_action(client, "reattempt", "DLV100001", {"date": "2026-12-24", "window": "morning"}, "k1")
    adapter.write_action(client, "address_update", "DLV100001", {"address_line": "Flat 9, Lake Road", "pincode": "600020"}, "k2")
    raw = adapter.get_shipment(client, "DLV100001")
    assert not adapter.is_applied("reattempt", {"date": "2026-12-24", "window": "evening"}, raw)
    assert not adapter.is_applied("address_update", {"address_line": "Flat 9, Lake Road", "pincode": "600020", "landmark": "Ganesh temple"}, raw)


# ------------------------------------------------------------------ STOP: the TMS refuses every write after it
def test_stop_waits_for_what_was_agreed_before(app_client, tms_key, monkeypatch):
    monkeypatch.setattr(settings, "eval_patience", 0)
    cid, _ = start(app_client, "DLV100004", tms_key)
    say(app_client, cid, "tomorrow evening")
    tms_down()
    say(app_client, cid, "yes"), say(app_client, cid, "STOP")
    tms_up()
    assert [(i.action, i.status) for i in items(cid)] == [("reattempt", "pending"), ("opt_out", "pending")]
    due_now(cid)
    with db.SessionLocal() as s:  # the booking has to wait a little longer. Then the STOP waits too: the TMS would refuse the booking after it
        s.query(OutboxItem).filter_by(action="reattempt").update({"next_attempt_at": utcnow() + timedelta(minutes=5)})
        s.commit()
    jobs.tick()
    with db.SessionLocal() as s:
        assert writes(tms_key) == [] and jobs.seconds_until_due(s) > 200  # and nobody asks the database every second until then
    for _ in range(3):
        due_now(cid), jobs.tick()
    assert [w["action"] for w in writes(tms_key)] == ["reattempt", "opt_out"] and conv(cid).state == "RESOLVED"
    assert events(cid).count("MSG_OUT") == 4  # opening, plan, "saving it", "stopped". Nothing after the STOP


def test_stop_reaches_the_tms_even_if_it_is_down_at_first(app_client, tms_key, monkeypatch):
    monkeypatch.setattr(settings, "eval_patience", 0)
    cid, _ = start(app_client, "DLV100004", tms_key)
    tms_down()
    assert "unsubscribe" in "".join(say(app_client, cid, "STOP")) and writes(tms_key) == []
    tms_up(), due_now(cid), jobs.tick()
    assert [w["action"] for w in writes(tms_key)] == ["opt_out"] and conv(cid).state == "OPTED_OUT"


def test_stop_in_another_app_before_our_write(app_client, tms_key):
    """The customer has blocked us somewhere else since the chat began. The TMS says 409, and a person takes over."""
    cid, _ = start(app_client, "DLV100004", tms_key)
    say(app_client, cid, "tomorrow evening")
    mock.tenants[tms_key].shipments["DLV100004"]["opted_out"] = True
    reply = say(app_client, cid, "yes")
    assert "team" in "".join(reply) and writes(tms_key) == []
    assert conv(cid).mode == "human" and "OPTED_OUT" in items(cid)[0].last_error
