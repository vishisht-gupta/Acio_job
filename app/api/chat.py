"""Customer channel: a WhatsApp-style web chat at /c/{token}, with a voice call for those who don't reply."""
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import brands, db, jobs
from app.agent import orchestrator
from app.agent.templates import buttons
from app.config import settings
from app.models import Conversation, Message
from app.security import verify_chat_token

router = APIRouter(tags=["chat"])
STATIC = Path(__file__).parent.parent / "static"


class Inbound(BaseModel):
    text: str = Field(max_length=2000)


class CallEvent(BaseModel):
    event: Literal["answered", "declined", "missed", "ended"]


def _conv_id(token: str) -> str:
    if cid := verify_chat_token(token):
        return cid
    raise HTTPException(404, "chat not found")


@router.get("/c/{token}")
def chat_page(token: str):
    _conv_id(token)
    return FileResponse(STATIC / "chat.html")


@router.get("/api/chat/{token}")
def chat_info(token: str):
    with db.SessionLocal() as s:
        conv = s.get(Conversation, _conv_id(token))
        if not conv:
            raise HTTPException(404, "chat not found")
        return {"brand": brands.get_config(s, conv.brand_id)["display_name"], "awb": conv.awb, "state": conv.state, "mode": conv.mode,
                "language": conv.language, "ringing": orchestrator.is_ringing(conv)}


@router.get("/api/chat/{token}/messages")
def chat_messages(token: str, after: int = 0):
    with db.SessionLocal() as s:
        cid = _conv_id(token)
        rows = s.execute(select(Message).where(Message.conversation_id == cid, Message.id > after).order_by(Message.id)).scalars().all()
        language = s.scalar(select(Conversation.language).where(Conversation.id == cid)) if rows else None
        return [{"id": m.id, "direction": m.direction, "actor": "ops" if m.actor.startswith("ops") else m.actor,
                 "text": m.text, "at": m.created_at.isoformat() + "Z", "buttons": buttons(m.template_key, language)} for m in rows]


@router.post("/api/chat/{token}/messages")
def chat_send(token: str, body: Inbound):
    if not body.text.strip():
        raise HTTPException(400, "empty message")
    with db.SessionLocal() as s:
        try:
            replies = orchestrator.handle_inbound(s, _conv_id(token), body.text, jobs.client_for, settings.chat_patience)
        except orchestrator.UnknownConversation:
            raise HTTPException(404, "chat not found")
    jobs.wake()
    return {"messages": [{"text": t} for t in replies]}


@router.post("/api/chat/{token}/call")
def chat_call(token: str, body: CallEvent):
    with db.SessionLocal() as s:
        try:
            replies = orchestrator.call_event(s, _conv_id(token), body.event, jobs.client_for)
        except orchestrator.UnknownConversation:
            raise HTTPException(404, "chat not found")
    jobs.wake()
    return {"messages": [{"text": t} for t in replies]}
