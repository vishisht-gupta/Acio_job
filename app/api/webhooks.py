"""The TMS calls this address when a delivery has failed (ndr.created). It sometimes drops an event, so app/jobs.py polls as well.

A call is only a doorbell: we take the AWB from it and read the event from the TMS itself. So it doesn't matter how the
event is wrapped, and nobody can slip us a wrong customer. The secret keeps strangers from wasting our 30 calls a minute.
"""
import hmac
import time
from typing import Any

from fastapi import APIRouter, Body, Header, HTTPException

from app import db, jobs
from app.config import settings
from app.tms import adapter, demo
from app.tms.client import TMSClient, TMSError, record_call_to_db

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


def awbs_in(body: Any) -> list[str]:
    """{"awb": ..}, {"event": "ndr.created", "data": {"awb": ..}}, a list of them: the docs don't show the format."""
    if isinstance(body, dict) and body.get("awb"):
        return [str(body["awb"])]
    parts = body.values() if isinstance(body, dict) else body if isinstance(body, list) else []
    return [awb for part in parts for awb in awbs_in(part)]


@router.post("/ndr")
def ndr_webhook(body: Any = Body(...), secret: str = "", x_webhook_secret: str = Header(default="")):
    key = demo.console_key()
    if not settings.webhook_secret or not key:
        raise HTTPException(503, "webhook is off: set WEBHOOK_SECRET and TMS_API_KEY")
    if not hmac.compare_digest((secret or x_webhook_secret).encode(), settings.webhook_secret.encode()):
        raise HTTPException(401, "wrong webhook secret")
    awbs = awbs_in(body)
    if not awbs:
        raise HTTPException(422, "no awb in this event")
    result = {"created": 0, "duplicates": 0, "errors": []}
    client = TMSClient(key, recorder=record_call_to_db, max_retries=2)
    client.give_up_at = time.monotonic() + 20  # the TMS is waiting for our answer. What we miss, the next poll finds
    with db.SessionLocal() as s:
        for awb in dict.fromkeys(awbs):
            try:
                result["created" if jobs.ingest_event(s, key, adapter.get_event(client, awb), client) else "duplicates"] += 1
            except TMSError as e:
                result["errors"].append({"awb": awb, "error": str(e)})
    jobs.wake()
    return result
