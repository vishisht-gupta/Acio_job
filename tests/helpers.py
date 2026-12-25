from datetime import timedelta

from app import db
from app.db import today_ist, utcnow
from app.models import Conversation, OutboxItem, TimelineEvent
from app.tms import client as tms_client
from mock_tms import app as mock


def start(c, awb, key):
    r = c.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key})
    assert r.status_code == 200, r.text
    return r.json()["conversation_id"], [m["text"] for m in r.json()["messages"]]


def say(c, cid, text):
    r = c.post(f"/api/eval/conversations/{cid}/messages", json={"text": text})
    assert r.status_code == 200, r.text
    return [m["text"] for m in r.json()["messages"]]


def chat(c, awb, key, *messages):
    """Play a whole conversation. -> (conversation id, replies to the last message)"""
    cid, replies = start(c, awb, key)
    for m in messages:
        replies = say(c, cid, m)
    return cid, "\n".join(replies)


def writes(key, awb=None, action=None):
    """What the TMS really applied."""
    return [e for e in mock.tenants[key].ledger if awb in (None, e["awb"]) and action in (None, e["action"])]


def conv(cid) -> Conversation:
    with db.SessionLocal() as s:
        return s.get(Conversation, cid)


def items(cid) -> list[OutboxItem]:
    with db.SessionLocal() as s:
        return s.query(OutboxItem).filter_by(conversation_id=cid).order_by(OutboxItem.id).all()


def events(cid) -> list[str]:
    with db.SessionLocal() as s:
        return [e.type for e in s.query(TimelineEvent).filter_by(conversation_id=cid).order_by(TimelineEvent.id)]


def set_items(cid, **values):
    with db.SessionLocal() as s:
        s.query(OutboxItem).filter_by(conversation_id=cid).update(values)
        s.commit()


def tms_down():
    mock.CHAOS["error_rate"] = 1.0


def tms_up():
    mock.CHAOS["error_rate"] = 0.0
    tms_client.reset_breakers()


def due_now(cid):
    set_items(cid, next_attempt_at=utcnow() - timedelta(seconds=1))


def day(n):
    return today_ist() + timedelta(days=n)
