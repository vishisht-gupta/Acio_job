"""Push ingestion: the TMS POSTs new NDR events here. Polling (app/jobs.py) is the fallback.

Off until WEBHOOK_SECRET is set: an open webhook would let anybody make us message customers.
Accepts one event, a list, or {"events": [...]}. An event id we already know is ignored.
"""
import hmac
from typing import Any

from fastapi import APIRouter, Body, Header, HTTPException

from app import db, jobs
from app.config import settings
from app.tms import adapter
from app.tms.client import TMSError

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


@router.post("/ndr")
def ndr_webhook(body: Any = Body(...), x_webhook_secret: str = Header(default="")):
    if not settings.webhook_secret or not settings.tms_api_key:
        raise HTTPException(503, "webhook is off: set WEBHOOK_SECRET and TMS_API_KEY")
    if not hmac.compare_digest(x_webhook_secret.encode(), settings.webhook_secret.encode()):
        raise HTTPException(401, "wrong webhook secret")
    raws = body.get("events", [body]) if isinstance(body, dict) else body
    if not isinstance(raws, list) or not all(isinstance(r, dict) for r in raws):
        raise HTTPException(422, "expected an event or a list of events")
    result = {"created": 0, "duplicates": 0, "errors": []}
    with db.SessionLocal() as s:
        for ev in map(adapter.normalize_event, raws):
            try:
                if not ev["awb"]:
                    raise TMSError("missing awb")
                result["created" if jobs.ingest_event(s, settings.tms_api_key, ev) else "duplicates"] += 1
            except TMSError as e:
                result["errors"].append({"event": ev["event_id"], "error": str(e)})
    jobs.wake()
    return result
