"""Reminders, night hours, new NDR events, and a scheduler that lets the database sleep."""
import threading
import time
from datetime import datetime, timedelta

import pytest
from sqlalchemy import event

from app import db, jobs
from app.config import settings
from app.db import utcnow
from app.models import Brand, Conversation
from app.security import chat_token
from app.tms import adapter
from app.tms.client import TMSClient
from mock_tms import app as mock
from tests.helpers import chat, conv, events, say, start, writes


def silent_for(cid, hours):
    with db.SessionLocal() as s:
        s.get(Conversation, cid).last_outbound_at = utcnow() - timedelta(hours=hours)
        s.commit()


# ------------------------------------------------------------------ reminders
def test_one_reminder_then_close(app_client, tms_key):
    cid, _ = start(app_client, "DLV100004", tms_key)
    assert jobs.tick()["reminders_sent"] == 0  # too early
    silent_for(cid, 5)
    assert [jobs.tick()["reminders_sent"] for _ in range(3)] == [1, 0, 0]
    silent_for(cid, 25)
    jobs.tick()
    assert conv(cid).state == "CLOSED_NO_REPLY" and events(cid).count("REMINDER_SENT") == 1
    assert "YES" in "".join(say(app_client, cid, "tomorrow evening please"))  # a late answer reopens the chat


def test_two_workers_send_one_reminder(app_client, tms_key, monkeypatch):
    cid, _ = start(app_client, "DLV100004", tms_key)
    silent_for(cid, 5)
    both_have_read_the_list, take = threading.Barrier(2, timeout=10), jobs._take

    def take_together(*args, **change):
        both_have_read_the_list.wait()
        return take(*args, **change)
    monkeypatch.setattr(jobs, "_take", take_together)
    threads = [threading.Thread(target=jobs.tick) for _ in range(2)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert events(cid).count("REMINDER_SENT") == 1


def test_no_reminder_after_an_answer_or_stop(app_client, tms_key):
    done, _ = chat(app_client, "DLV100004", tms_key, "tomorrow evening", "yes")
    stopped, _ = chat(app_client, "DLV100001", tms_key, "STOP")
    for cid in (done, stopped):
        silent_for(cid, 48)
    assert jobs.tick()["reminders_sent"] == 0


def test_stop_in_one_chat_silences_the_others(app_client, tms_key):
    other, _ = start(app_client, "DLV100004", tms_key)
    chat(app_client, "DLV100004", tms_key, "STOP")
    assert conv(other).state == "OPTED_OUT"
    with db.SessionLocal() as s:  # even if a chat were still open, the opt-out list is checked before every message
        s.get(Conversation, other).state = "AWAITING_REPLY"
        s.commit()
    silent_for(other, 5)
    before = events(other).count("MSG_OUT")
    assert jobs.tick()["reminders_sent"] == 0 and events(other).count("MSG_OUT") == before


# ------------------------------------------------------------------ the voice call
def ring_after_the_reminder(app_client, hook):
    """-> (conversation id, its chat link). The customer has answered neither the first message nor the reminder."""
    app_client.post("/api/webhooks/ndr", json=EVENT, headers=hook)
    with db.SessionLocal() as s:
        cid = s.query(Conversation).one().id
    for hours in (5, 5):
        silent_for(cid, hours), jobs.tick()
    return cid, f"/api/chat/{chat_token(cid)}"


def test_voice_call_after_the_reminder(app_client, hook):
    cid, link = ring_after_the_reminder(app_client, hook)
    assert events(cid).count("CALL_STARTED") == 1 and app_client.get(link).json()["ringing"] is True
    first = app_client.post(f"{link}/call", json={"event": "answered"}).json()["messages"]
    assert "नमस्ते" in first[0]["text"]  # Hinglish becomes Hindi: voices can't read Hindi in English letters
    app_client.post(f"{link}/messages", json={"text": "कल शाम"}), app_client.post(f"{link}/messages", json={"text": "हाँ"})
    app_client.post(f"{link}/call", json={"event": "ended"})
    assert conv(cid).state == "RESOLVED" and len(writes("sk_hook")) == 1
    silent_for(cid, 5), jobs.tick()
    assert events(cid).count("CALL_STARTED") == 1  # one call, whatever happens


def test_nobody_picks_up(app_client, hook):
    cid, link = ring_after_the_reminder(app_client, hook)
    with db.SessionLocal() as s:
        assert jobs.seconds_until_due(s) <= 45
        s.get(Conversation, cid).call_at = utcnow() - timedelta(seconds=50)
        s.commit()
    assert app_client.get(link).json()["ringing"] is False
    jobs.tick()
    assert "CALL_MISSED" in events(cid)
    assert app_client.post(f"{link}/call", json={"event": "answered"}).json()["messages"] == []  # too late
    silent_for(cid, 25), jobs.tick()
    assert conv(cid).state == "CLOSED_NO_REPLY"


def test_a_brand_can_switch_calls_off(app_client, hook):
    with db.SessionLocal() as s:
        s.get(Brand, "acme-beauty").config = {"voice_call": False}
        s.commit()
    cid, _ = ring_after_the_reminder(app_client, hook)
    assert "CALL_STARTED" not in events(cid)


# ------------------------------------------------------------------ night
@pytest.mark.parametrize("utc, expected", [
    ("2026-12-23 06:00", "2026-12-23 06:00"),   # 11:30 IST: fine
    ("2026-12-23 16:00", "2026-12-24 03:30"),   # 21:30 IST: wait until 9:00
    ("2026-12-23 20:00", "2026-12-24 03:30"),   # 01:30 IST the next day
    ("2026-12-24 03:29", "2026-12-24 03:30")])  # 08:59 IST
def test_next_allowed(monkeypatch, utc, expected):
    monkeypatch.setattr(settings, "day_starts_at", 9), monkeypatch.setattr(settings, "day_ends_at", 21)
    assert jobs.next_allowed(datetime.fromisoformat(utc)) == datetime.fromisoformat(expected)


def test_event_at_night_waits_for_the_morning(monkeypatch):
    morning = utcnow() + timedelta(hours=8)
    monkeypatch.setattr(jobs, "next_allowed", lambda now: max(now, morning))
    with db.SessionLocal() as s:
        ev = adapter.normalize_event({"event_id": "N1", "awb": "DLV100000", "reason_code": "CUSTOMER_UNREACHABLE"})
        assert jobs.ingest_event(s, "sk_night", ev)
        c = s.query(Conversation).one()
        assert "MSG_OUT" not in events(c.id) and jobs.tick()["openings_sent"] == 0
        assert 7.9 * 3600 < jobs.seconds_until_due(s) or jobs.LONGEST_SLEEP == jobs.seconds_until_due(s)
        c.send_after = utcnow() - timedelta(seconds=1)
        s.commit()
    assert [jobs.tick()["openings_sent"] for _ in range(2)] == [1, 0]
    assert "MSG_OUT" in events(c.id)


# ------------------------------------------------------------------ the database can sleep
def test_idle_scheduler_does_not_touch_the_database(app_client, tms_key):
    chat(app_client, "DLV100004", tms_key, "tomorrow evening", "yes")
    queries = []
    listen = lambda *a: queries.append(a[2])
    scheduler = jobs.Scheduler()
    scheduler.start()
    time.sleep(0.7)  # the first round
    event.listen(db.engine, "before_cursor_execute", listen)
    try:
        time.sleep(2.5)
        app_client.get("/healthz")  # what the uptime pinger calls all day
        assert queries == []
        jobs.wake()  # but new work wakes it at once
        time.sleep(0.7)
        assert queries
    finally:
        event.remove(db.engine, "before_cursor_execute", listen)
        scheduler.stop()
        scheduler.join(timeout=5)


def test_alarm_clock(app_client, tms_key):
    with db.SessionLocal() as s:
        assert jobs.seconds_until_due(s) == jobs.LONGEST_SLEEP
    start(app_client, "DLV100004", tms_key)
    with db.SessionLocal() as s:
        assert abs(jobs.seconds_until_due(s) - settings.reminder_after_seconds) < 60


# ------------------------------------------------------------------ new failed deliveries
@pytest.fixture
def hook(monkeypatch):
    monkeypatch.setattr(settings, "tms_api_key", "sk_hook")
    monkeypatch.setattr(settings, "webhook_secret", "s3cret")
    return {"X-Webhook-Secret": "s3cret"}


EVENT = {"event_id": "NDR-00001", "awb": "DLV100000", "reason_code": "CUSTOMER_UNREACHABLE"}


def test_webhook_opens_one_chat_per_event(app_client, hook):
    assert app_client.post("/api/webhooks/ndr", json=EVENT).status_code == 401
    assert app_client.post("/api/webhooks/ndr", json=EVENT, headers=hook).json()["created"] == 1
    assert app_client.post("/api/webhooks/ndr", json={"events": [EVENT]}, headers=hook).json() == {"created": 0, "duplicates": 1, "errors": []}
    assert app_client.post("/api/webhooks/ndr", json=["nonsense"], headers=hook).status_code == 422


def test_the_same_event_twice_at_the_same_moment(app_client, hook):
    """Webhook senders repeat a delivery when we answer slowly. The customer must not get two messages."""
    from app.tms.client import record_call_to_db
    gate, results = threading.Barrier(4), []

    def deliver():
        ev = adapter.normalize_event(EVENT)
        client = TMSClient("sk_hook", recorder=record_call_to_db)
        gate.wait()
        with db.SessionLocal() as s:
            results.append(jobs.ingest_event(s, "sk_hook", ev, client))
    threads = [threading.Thread(target=deliver) for _ in range(4)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert sorted(results) == [False, False, False, True]
    with db.SessionLocal() as s:
        assert [events(c.id).count("MSG_OUT") for c in s.query(Conversation)] == [1]


def test_webhook_is_off_without_a_secret(app_client, monkeypatch):
    monkeypatch.setattr(settings, "tms_api_key", "sk_hook")
    assert app_client.post("/api/webhooks/ndr", json=EVENT).status_code == 503


def test_next_failed_attempt_replaces_the_old_chat(app_client, hook):
    app_client.post("/api/webhooks/ndr", json=EVENT, headers=hook)
    app_client.post("/api/webhooks/ndr", json={**EVENT, "event_id": "NDR-2", "attempt_no": 2}, headers=hook)
    with db.SessionLocal() as s:
        assert sorted(c.state for c in s.query(Conversation)) == ["AWAITING_REPLY", "SUPERSEDED"]


def test_polling_resumes_and_stops_at_the_cap(monkeypatch):
    monkeypatch.setattr(settings, "poll_max_total", 7)
    with db.SessionLocal() as s:
        assert [jobs.poll_ndr_events(s, "sk_poll", max_new=5) for _ in range(3)] == [5, 2, None]  # None: never poll again
        assert s.query(Conversation).count() == 7


def test_polling_through_random_errors_misses_nothing(monkeypatch):
    monkeypatch.setattr(settings, "poll_max_total", 0)
    mock.CHAOS["error_rate"] = 0.3
    with db.SessionLocal() as s:
        for _ in range(30):
            from app.tms.client import reset_breakers
            reset_breakers()
            jobs.poll_ndr_events(s, "sk_poll", max_new=1000)
        assert s.query(Conversation).count() == 60


def test_parallel_starts_for_a_brand_nobody_has_seen(tms_key):
    """The first two chats of a new brand arrive at the same moment: both must work."""
    from app.agent import orchestrator
    errors, gate = [], threading.Barrier(4)

    def go(i):
        shp = adapter.get_shipment(TMSClient(tms_key), "DLV100004") | {"brand_id": "brand-new"}
        ev = adapter.normalize_event({"event_id": f"E{i}", "awb": "DLV100004", "reason_code": "X"})
        gate.wait()
        try:
            with db.SessionLocal() as s:
                orchestrator.start_conversation(s, tenant_ref="t", tms_key=tms_key, shipment=shp, event=ev, force_new=True)
        except Exception as e:
            errors.append(e)
    threads = [threading.Thread(target=go, args=(i,)) for i in range(4)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert errors == []
