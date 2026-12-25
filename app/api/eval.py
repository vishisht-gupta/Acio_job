"""Test hooks for the organisers' automated tests. Paths and fields must NOT change.

Switched on with EVAL_HOOKS_ENABLED=true. They drive the same agent as the live chat.
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import db, jobs
from app.agent import orchestrator
from app.config import settings
from app.security import tenant_ref
from app.tms import adapter, demo
from app.tms.client import TMSClient, TMSError, TMSPermanentError, record_call_to_db

router = APIRouter(prefix="/api/eval", tags=["eval"])


class StartBody(BaseModel):
    awb: str
    tms_api_key: str


class MessageBody(BaseModel):
    text: str


def _guard():
    if not settings.eval_hooks_enabled:
        raise HTTPException(404, "Not found")


@router.post("/conversations")
def start(body: StartBody):
    _guard()
    awb, key = body.awb.strip(), body.tms_api_key.strip()
    if demo.is_demo(key):
        with db.SessionLocal() as s:
            demo.start_over(s, awb)
    try:
        shipment, event = adapter.get_ndr_for_awb(TMSClient(key, recorder=record_call_to_db), awb)
    except TMSPermanentError as e:
        raise HTTPException(404 if e.status == 404 else 400, f"the TMS refused the lookup: HTTP {e.status}")
    except TMSError as e:
        raise HTTPException(503, f"TMS unavailable: {e}")
    with db.SessionLocal() as s:
        conv, texts = orchestrator.start_conversation(s, tenant_ref=tenant_ref(key), tms_key=key, shipment=shipment, event=event,
                                                      force_new=True, channel="eval")
    jobs.wake()
    return {"conversation_id": conv.id, "messages": [{"text": t} for t in texts]}


@router.post("/conversations/{conversation_id}/messages")
def message(conversation_id: str, body: MessageBody):
    """Returns when the agent has finished acting on the message, TMS write included."""
    _guard()
    with db.SessionLocal() as s:
        try:
            texts = orchestrator.handle_inbound(s, conversation_id, body.text, jobs.client_for, settings.eval_patience)
        except orchestrator.UnknownConversation:
            raise HTTPException(404, "conversation not found")
    jobs.wake()
    return {"messages": [{"text": t} for t in texts]}
