"""Data model. See ARCHITECTURE.md §3 for the reasoning behind each table."""
import uuid

from sqlalchemy import JSON, Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text

from app.db import Base, utcnow


def _uuid() -> str:
    return uuid.uuid4().hex


# Conversation states
AWAITING_REPLY = "AWAITING_REPLY"
COLLECTING = "COLLECTING"
CONFIRMING = "CONFIRMING"
WRITING_BACK = "WRITING_BACK"
RESOLVED = "RESOLVED"
RTO_CONFIRMED = "RTO_CONFIRMED"
OPTED_OUT = "OPTED_OUT"
CLOSED_ABUSE = "CLOSED_ABUSE"
CLOSED_NO_REPLY = "CLOSED_NO_REPLY"
SUPERSEDED = "SUPERSEDED"          # a newer chat about the same parcel took over

OPEN_STATES = (AWAITING_REPLY, COLLECTING, CONFIRMING)


class Brand(Base):
    __tablename__ = "brands"
    id = Column(String(64), primary_key=True)
    name = Column(String(200), nullable=False)
    config = Column(JSON, nullable=False, default=dict)


class Shipment(Base):
    __tablename__ = "shipments"
    # tenant_ref = hash of the TMS api key: the same AWB can exist in two sandbox tenants
    id = Column(String(120), primary_key=True)  # f"{tenant_ref}:{awb}"
    tenant_ref = Column(String(32), nullable=False, index=True)
    awb = Column(String(64), nullable=False, index=True)
    brand_id = Column(String(64), nullable=False)
    order_ref = Column(String(64))
    customer_name = Column(String(200))
    phone = Column(String(32))
    phone_hash = Column(String(64), index=True)
    address = Column(JSON, default=dict)
    pincode = Column(String(10))
    state = Column(String(64))
    city = Column(String(64))
    cod_amount = Column(Float)
    payment_mode = Column(String(16))
    preferred_language = Column(String(16))
    raw = Column(JSON, default=dict)
    fetched_at = Column(DateTime)  # when `raw` was read from the TMS


class NdrEvent(Base):
    __tablename__ = "ndr_events"
    id = Column(String(160), primary_key=True)  # f"{tenant_ref}:{event_id}" -> dedupe
    tenant_ref = Column(String(32), nullable=False)
    event_id = Column(String(120), nullable=False)
    awb = Column(String(64), nullable=False, index=True)
    reason_code = Column(String(64))
    reason_text = Column(Text)
    attempt_no = Column(Integer)
    raw = Column(JSON, default=dict)
    received_at = Column(DateTime, default=utcnow)


class Conversation(Base):
    __tablename__ = "conversations"
    id = Column(String(32), primary_key=True, default=_uuid)
    tenant_ref = Column(String(32), nullable=False)
    shipment_id = Column(String(120), ForeignKey("shipments.id"), nullable=False, index=True)
    awb = Column(String(64), nullable=False, index=True)
    ndr_event_id = Column(String(160), index=True)
    dedupe_key = Column(String(160), unique=True)  # the NDR event id for live chats: one event, one chat. NULL for tests
    brand_id = Column(String(64))
    reason_category = Column(String(32))
    state = Column(String(32), nullable=False, default=AWAITING_REPLY, index=True)
    mode = Column(String(16), nullable=False, default="agent")  # agent | human
    language = Column(String(16), default="en")
    slots = Column(JSON, default=dict)
    version = Column(Integer, default=1)
    reminder_count = Column(Integer, default=0)
    needs_attention = Column(Boolean, default=False)
    attention_reason = Column(String(40))  # the last event that asked for a person
    outcome_type = Column(String(40))
    call_at = Column(DateTime)             # the one voice call to a customer who doesn't reply
    call_status = Column(String(16))       # ringing | answered | declined | missed | ended | off
    channel = Column(String(16), default="webchat")
    tms_key_enc = Column(Text)  # Fernet-encrypted TMS api key (needed for later write-backs)
    created_at = Column(DateTime, default=utcnow, index=True)
    send_after = Column(DateTime)  # opening message waits until then (we don't write at night)
    last_inbound_at = Column(DateTime)
    last_outbound_at = Column(DateTime)
    resolved_at = Column(DateTime)


class Message(Base):
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(String(32), ForeignKey("conversations.id"), index=True, nullable=False)
    direction = Column(String(4), nullable=False)  # in | out
    actor = Column(String(40), nullable=False)  # customer | agent | ops:<name> | system
    text = Column(Text, nullable=False)
    template_key = Column(String(40))
    created_at = Column(DateTime, default=utcnow)


class Outcome(Base):
    __tablename__ = "outcomes"
    id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(String(32), ForeignKey("conversations.id"), index=True)
    type = Column(String(40), nullable=False)
    payload = Column(JSON, default=dict)
    version = Column(Integer, default=1)
    created_at = Column(DateTime, default=utcnow)


class OutboxItem(Base):
    __tablename__ = "tms_outbox"
    id = Column(Integer, primary_key=True, autoincrement=True)
    outcome_id = Column(Integer, ForeignKey("outcomes.id"), index=True)
    conversation_id = Column(String(32), index=True)
    tenant_ref = Column(String(32))
    awb = Column(String(64))
    seq = Column(Integer, default=0)  # order within an outcome (address before reattempt)
    action = Column(String(32), nullable=False)
    payload = Column(JSON, default=dict)
    idempotency_key = Column(String(64), nullable=False, unique=True)
    status = Column(String(16), default="pending", index=True)  # pending|in_flight|confirmed|failed|superseded
    locked_until = Column(DateTime)       # a worker's claim on this row; expires, so a crash can't block it
    before = Column(JSON)                 # fingerprint of the shipment before our first send
    sends = Column(Integer, default=0)    # how often the write really went out
    attempts = Column(Integer, default=0)
    next_attempt_at = Column(DateTime, default=utcnow)
    last_error = Column(Text)
    created_at = Column(DateTime, default=utcnow)
    confirmed_at = Column(DateTime)


class TmsCall(Base):
    __tablename__ = "tms_calls"
    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_ref = Column(String(32))
    method = Column(String(8))
    path = Column(String(300))
    status_code = Column(Integer)
    latency_ms = Column(Integer)
    attempt = Column(Integer)
    error = Column(Text)
    idempotency_key = Column(String(64))
    created_at = Column(DateTime, default=utcnow)


class TimelineEvent(Base):
    __tablename__ = "timeline_events"
    id = Column(Integer, primary_key=True, autoincrement=True)
    shipment_id = Column(String(120), index=True)
    conversation_id = Column(String(32), index=True)
    type = Column(String(40), nullable=False)
    actor = Column(String(40), default="system")
    data = Column(JSON, default=dict)
    created_at = Column(DateTime, default=utcnow)


class OptOut(Base):
    __tablename__ = "opt_outs"
    tenant_ref = Column(String(32), primary_key=True)  # STOP counts for one TMS account, not for all of them
    phone_hash = Column(String(64), primary_key=True)
    awb = Column(String(64))
    created_at = Column(DateTime, default=utcnow)


class LlmCall(Base):
    __tablename__ = "llm_calls"
    id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(String(32), index=True)
    model = Column(String(100))
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    cost_inr = Column(Float, default=0.0)
    latency_ms = Column(Integer)
    ok = Column(Boolean, default=True)
    created_at = Column(DateTime, default=utcnow)


class IngestCheckpoint(Base):
    __tablename__ = "ingest_checkpoints"
    tenant_ref = Column(String(32), primary_key=True)
    cursor = Column(String(300))
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)
