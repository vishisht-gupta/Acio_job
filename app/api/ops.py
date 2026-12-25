"""Ops console API (M5): login, live list, conversation view, takeover, metrics, brand config."""
import hmac
from datetime import timedelta

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import desc, or_, select

from app import brands, db, jobs, metrics, timeline
from app.agent import orchestrator
from app.agent.pii import mask_for_logs, mask_phone
from app.config import settings
from app.db import utcnow
from app.models import COLLECTING, OPEN_STATES, RESOLVED, WRITING_BACK, Brand, Conversation, Message, OutboxItem, Shipment, TimelineEvent
from app.security import chat_token, ops_session, tenant_ref, verify_ops_session
from app.tms import adapter, demo
from app.tms.client import TMSClient, TMSError, record_call_to_db

router = APIRouter(prefix="/api/ops", tags=["ops"])


class Login(BaseModel):
    username: str
    password: str


class OpsMessage(BaseModel):
    text: str


class StartDemo(BaseModel):
    awb: str
    tms_api_key: str | None = None


class TestParcel(BaseModel):
    reason_code: str
    language: str | None = None


class BrandConfig(BaseModel):
    name: str | None = None
    config: dict


def current_operator(ops_session_cookie: str | None = Cookie(default=None, alias="ops_session")) -> str:
    user = verify_ops_session(ops_session_cookie)
    if not user:
        raise HTTPException(401, "login required")
    return user


@router.post("/login")
def login(body: Login, response: Response):
    if not (hmac.compare_digest(body.username.encode(), settings.ops_username.encode())
            and hmac.compare_digest(body.password.encode(), settings.ops_password.encode())):
        raise HTTPException(401, "wrong username or password")
    response.set_cookie("ops_session", ops_session(body.username), httponly=True, samesite="lax", max_age=12 * 3600,
                        secure=settings.public_base_url.startswith("https"))
    return {"ok": True, "user": body.username}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie("ops_session")
    return {"ok": True}


@router.get("/me")
def me(user: str = Depends(current_operator)):
    return {"user": user, "demo_parcels": demo.PARCELS if settings.demo_tms else {}, "only_demo": demo.is_demo(demo.console_key()),
            "sandbox": bool(settings.tms_api_key)}


def _conv_summary(c: Conversation, shp: Shipment | None) -> dict:
    return {
        "id": c.id, "awb": c.awb, "brand_id": c.brand_id, "state": c.state, "mode": c.mode,
        "reason": c.reason_category, "language": c.language, "needs_attention": c.needs_attention,
        "attention_reason": c.attention_reason if c.needs_attention else None, "outcome": c.outcome_type,
        "customer": shp.customer_name if shp else None,
        "phone": mask_phone(shp.phone if shp else None), "channel": c.channel, "demo": c.tenant_ref == tenant_ref(demo.KEY),
        "created_at": c.created_at.isoformat() + "Z" if c.created_at else None,
        "last_activity": max(filter(None, [c.last_inbound_at, c.last_outbound_at, c.created_at])).isoformat() + "Z",
    }


@router.get("/conversations")
def list_conversations(state: str | None = None, reason: str | None = None, language: str | None = None,
                       brand: str | None = None, attention: bool = False, days: int | None = None, q: str | None = None, limit: int = 200,
                       user: str = Depends(current_operator)):
    with db.SessionLocal() as s:
        stmt = select(Conversation, Shipment).join(Shipment, Shipment.id == Conversation.shipment_id)
        if state:
            stmt = stmt.where(Conversation.state == state)
        if reason:
            stmt = stmt.where(Conversation.reason_category == reason)
        if language:
            stmt = stmt.where(Conversation.language == language)
        if brand:
            stmt = stmt.where(Conversation.brand_id == brand)
        if attention:
            stmt = stmt.where(Conversation.needs_attention.is_(True))
        if days:
            stmt = stmt.where(Conversation.created_at > utcnow() - timedelta(days=days))
        if q:
            stmt = stmt.where(or_(Conversation.awb.ilike(f"%{q}%"), Shipment.customer_name.ilike(f"%{q}%")))
        rows = s.execute(stmt.order_by(desc(Conversation.created_at)).limit(min(limit, 500))).all()
        return [_conv_summary(c, shp) for c, shp in rows]


@router.get("/conversations/{cid}")
def conversation_detail(cid: str, user: str = Depends(current_operator)):
    with db.SessionLocal() as s:
        c = s.get(Conversation, cid)
        if not c:
            raise HTTPException(404)
        shp = s.get(Shipment, c.shipment_id)
        msgs = s.execute(select(Message).where(Message.conversation_id == cid).order_by(Message.id)).scalars().all()
        events = s.execute(select(TimelineEvent).where(TimelineEvent.shipment_id == c.shipment_id)
                           .order_by(TimelineEvent.id)).scalars().all()
        writes = s.execute(select(OutboxItem).where(OutboxItem.conversation_id == cid).order_by(OutboxItem.id)).scalars().all()
        return {
            **_conv_summary(c, shp),
            "slots": {k: mask_phone(v) if k == "alt_phone" else v for k, v in orchestrator.facts(c.slots or {}).items()},
            "address": ((shp.raw or {}).get("address") or shp.address) if shp else None, "pincode": shp.pincode if shp else None,
            "cod_amount": shp.cod_amount if shp else None, "item": shp.item if shp else None, "payment_mode": shp.payment_mode if shp else None,
            "day_is_open": c.state == RESOLVED and (c.slots or {}).get("awaiting") == "confirm",  # we proposed one, no answer yet
            "chat_link": f"{settings.public_base_url}/c/{chat_token(c.id)}",
            "messages": [{"id": m.id, "direction": m.direction, "actor": m.actor, "text": m.text,
                          "at": m.created_at.isoformat() + "Z"} for m in msgs],
            "timeline": [{"id": e.id, "type": e.type, "actor": e.actor, "data": e.data, "conversation_id": e.conversation_id,
                          "at": e.created_at.isoformat() + "Z"} for e in events],
            "writebacks": [{"id": w.id, "action": w.action, "status": w.status, "sends": w.sends, "last_error": w.last_error,
                            "idempotency_key": w.idempotency_key[:12] + "…",
                            "payload": {k: mask_for_logs(v) if isinstance(v, str) else v for k, v in (w.payload or {}).items()}}
                           for w in writes],
        }


@router.post("/conversations/{cid}/takeover")
def takeover(cid: str, user: str = Depends(current_operator)):
    with db.SessionLocal() as s:
        c = s.get(Conversation, cid)
        if not c:
            raise HTTPException(404)
        with orchestrator.conversation_lock(cid):
            s.refresh(c)
            c.mode = "human"
            timeline.add(s, c.shipment_id, c.id, "TAKEOVER", actor=f"ops:{user}")
            s.commit()
        return {"ok": True, "mode": c.mode}


@router.post("/conversations/{cid}/handback")
def handback(cid: str, user: str = Depends(current_operator)):
    with db.SessionLocal() as s:
        c = s.get(Conversation, cid)
        if not c:
            raise HTTPException(404)
        with orchestrator.conversation_lock(cid):
            s.refresh(c)
            c.mode = "agent"
            c.needs_attention = False
            if c.state == WRITING_BACK:  # the last write failed: the agent may collect a new decision
                c.state, c.version = COLLECTING, c.version + 1
                c.slots = {**(c.slots or {}), "shown": None, "awaiting": None}
            timeline.add(s, c.shipment_id, c.id, "HANDBACK", actor=f"ops:{user}")
            s.commit()
        return {"ok": True, "mode": c.mode}


@router.post("/conversations/{cid}/call")
def call_customer(cid: str, user: str = Depends(current_operator)):
    """Ring the customer now instead of waiting for the scheduler."""
    with db.SessionLocal() as s:
        c = s.get(Conversation, cid)
        if not c:
            raise HTTPException(404)
        if c.mode != "agent" or c.state not in OPEN_STATES or orchestrator.is_opted_out(s, s.get(Shipment, c.shipment_id)):
            raise HTTPException(409, "the agent can only call about a chat that it is still working on")
        orchestrator.ring(s, c, actor=f"ops:{user}")
        s.commit()
        jobs.wake()
        return {"ok": True}


@router.post("/conversations/{cid}/handled")
def handled(cid: str, user: str = Depends(current_operator)):
    """Somebody looked at it: take the chat off the "needs a person" list."""
    with db.SessionLocal() as s:
        c = s.get(Conversation, cid)
        if not c:
            raise HTTPException(404)
        timeline.add(s, c.shipment_id, c.id, "HANDLED", actor=f"ops:{user}", reason=c.attention_reason)
        c.needs_attention = False
        s.commit()
        return {"ok": True}


@router.post("/conversations/{cid}/messages")
def ops_message(cid: str, body: OpsMessage, user: str = Depends(current_operator)):
    with db.SessionLocal() as s:
        c = s.get(Conversation, cid)
        if not c:
            raise HTTPException(404)
        if c.mode != "human":
            raise HTTPException(409, "take over the conversation before replying")
        if not body.text.strip():
            raise HTTPException(400, "empty message")
        if orchestrator.is_opted_out(s, s.get(Shipment, c.shipment_id)):
            raise HTTPException(409, "customer opted out")
        s.add(Message(conversation_id=cid, direction="out", actor=f"ops:{user}", text=body.text.strip()[:2000]))
        c.last_outbound_at = utcnow()
        timeline.add(s, c.shipment_id, c.id, "OPS_MESSAGE", actor=f"ops:{user}")
        s.commit()
        return {"ok": True}


@router.get("/metrics")
def get_metrics(user: str = Depends(current_operator)):
    with db.SessionLocal() as s:
        return metrics.compute(s)


@router.post("/start")
def start_demo(body: StartDemo, user: str = Depends(current_operator)):
    """Start a conversation for an AWB from the TMS (uses TMS_API_KEY unless one is given)."""
    awb, key = body.awb.strip(), body.tms_api_key or demo.console_key()
    if not key:
        raise HTTPException(400, "set TMS_API_KEY or pass tms_api_key")
    if demo.is_demo(key):
        with db.SessionLocal() as s:
            demo.start_over(s, awb)
    client = TMSClient(key, recorder=record_call_to_db)
    try:
        shipment, event = adapter.get_ndr_for_awb(client, awb)
    except TMSError as e:
        if e.status == 404:
            raise HTTPException(404, f"The TMS has no parcel {awb}")
        raise HTTPException(502, f"TMS lookup failed: {e}")
    with db.SessionLocal() as s:
        conv, texts = orchestrator.start_conversation(s, tenant_ref=tenant_ref(key), tms_key=key, shipment=shipment,
                                                      event=event, force_new=True)
        timeline.add(s, conv.shipment_id, conv.id, "STARTED_BY_OPS", actor=f"ops:{user}")
        s.commit()
        jobs.wake()
        return {"conversation_id": conv.id, "chat_link": f"{settings.public_base_url}/c/{chat_token(conv.id)}",
                "messages": texts}


@router.post("/test-parcel")
def test_parcel(body: TestParcel, user: str = Depends(current_operator)):
    """Let the sandbox create a new failed delivery, so that everybody can play its customer."""
    if not settings.tms_api_key:
        raise HTTPException(400, "this needs a sandbox key: set TMS_API_KEY")
    try:
        return {"awb": adapter.create_test_parcel(TMSClient(settings.tms_api_key, recorder=record_call_to_db), body.reason_code, body.language)}
    except TMSError as e:
        raise HTTPException(502, f"The TMS could not create a parcel: {e}")


@router.post("/tick")
def run_tick(force_reminders: bool = False, user: str = Depends(current_operator)):
    """Run the scheduler once now (handy for demos: force_reminders=true skips the wait)."""
    return jobs.tick(force_reminders, poll_now=not force_reminders)


@router.get("/brands")
def list_brands(user: str = Depends(current_operator)):
    with db.SessionLocal() as s:
        return [{"id": b.id, "name": b.name, "config": brands.merged(b.config)}
                for b in s.execute(select(Brand).order_by(Brand.id)).scalars()]


@router.put("/brands/{brand_id}")
def update_brand(brand_id: str, body: BrandConfig, user: str = Depends(current_operator)):
    cfg = brands.merged(body.config)
    if unknown := set(body.config) - set(brands.DEFAULT_CONFIG):
        raise HTTPException(400, f"unknown settings: {', '.join(sorted(unknown))}")
    if not set(cfg["allowed_actions"]) <= set(brands.DEFAULT_CONFIG["allowed_actions"]):
        raise HTTPException(400, f"allowed_actions must be a subset of {brands.DEFAULT_CONFIG['allowed_actions']}")
    if not set(cfg["languages"]) <= {"en", "hinglish", "hi", "ta"}:
        raise HTTPException(400, "languages must be a subset of en, hinglish, hi, ta")
    if cfg.get("tone") not in ("friendly", "formal"):
        raise HTTPException(400, "tone must be friendly or formal")
    if cfg["default_window"] not in ("morning", "afternoon", "evening"):
        raise HTTPException(400, "default_window must be morning, afternoon or evening")
    with db.SessionLocal() as s:
        b = s.get(Brand, brand_id) or Brand(id=brand_id, name=body.name or brand_id)
        b.name = body.name or b.name
        b.config = body.config
        s.merge(b)
        s.commit()
        return {"ok": True}
