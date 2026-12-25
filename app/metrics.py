"""Ops metrics (M5) + cost per rescued shipment (G1)."""
from collections import Counter
from datetime import timedelta
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import utcnow
from app.models import (CLOSED_ABUSE, RESOLVED, RTO_CONFIRMED, SUPERSEDED, Conversation, LlmCall, Message, OutboxItem, TimelineEvent,
                        TmsCall)
from app.tms.client import any_breaker_open

RESCUE_TYPES = {"REATTEMPT_SCHEDULED", "ADDRESS_UPDATED", "PREPAID_SWITCH"}
RTO_COST_INR = (150, 200)  # what one return costs the brand, from the client brief


def pct(part: int, whole: int) -> float:
    return round(100.0 * part / whole, 1) if whole else 0.0


def compute(s: Session) -> dict:
    c = Conversation
    chats = s.execute(select(c.id, c.state, c.outcome_type, c.reason_category, c.language, c.needs_attention, c.created_at, c.resolved_at)).all()
    written = lambda *where: dict(s.execute(select(Message.conversation_id, func.count()).where(*where).group_by(Message.conversation_id)).all())
    sent, received = written(Message.direction == "out"), written(Message.direction == "in", Message.actor == "customer")
    counted = ["TAKEOVER", "ATTEMPT_DISPUTED", "OPTED_OUT", "CALL_STARTED", "CALL_ANSWERED"]
    events = dict(s.execute(select(TimelineEvent.type, func.count()).where(TimelineEvent.type.in_(counted)).group_by(TimelineEvent.type)).all())
    writes = dict(s.execute(select(OutboxItem.status, func.count()).group_by(OutboxItem.status)).all())

    contacted = [x for x in chats if sent.get(x.id) and x.state != SUPERSEDED]  # a newer chat about the same parcel counts instead
    replied = [x for x in contacted if received.get(x.id)]
    resolved = [x for x in chats if x.state in (RESOLVED, RTO_CONFIRMED)]
    rescued = {x.id for x in chats if x.state == RESOLVED and x.outcome_type in RESCUE_TYPES}
    minutes = sorted((x.resolved_at - x.created_at).total_seconds() / 60 for x in resolved if x.resolved_at)

    tms_calls = s.scalar(select(func.count()).select_from(TmsCall).where(TmsCall.created_at > utcnow() - timedelta(seconds=60)))
    llm_cost = s.scalar(select(func.coalesce(func.sum(LlmCall.cost_inr), 0.0))) or 0.0
    total_cost = llm_cost + sum(sent.values()) * settings.msg_cost_inr

    def by(name: str) -> dict:
        groups = {}
        for x in contacted:
            g = groups.setdefault(getattr(x, name) or "OTHER", {"contacted": 0, "rescued": 0})
            g["contacted"] += 1
            g["rescued"] += x.id in rescued
        return {k: {**g, "rescued_pct": pct(g["rescued"], g["contacted"])} for k, g in groups.items()}

    return {
        "total": len(chats),
        "contacted": len(contacted),
        "replied": len(replied),
        "reply_rate_pct": pct(len(replied), len(contacted)),
        "resolved": len(resolved),
        "rescued": len(rescued),
        "rescued_pct": pct(len(rescued), len(contacted)),
        "rto_confirmed": sum(x.state == RTO_CONFIRMED for x in chats),
        "rto_cost_at_stake_inr": [len(rescued) * cost for cost in RTO_COST_INR],
        "time_to_resolve_median_min": round(median(minutes), 1) if minutes else None,
        "time_to_resolve_p90_min": round(minutes[int(0.9 * (len(minutes) - 1))], 1) if minutes else None,
        "opted_out": events.get("OPTED_OUT", 0),
        "abuse_closed": sum(x.state == CLOSED_ABUSE for x in chats),
        "needs_attention": sum(bool(x.needs_attention) for x in chats),
        "human_takeovers": events.get("TAKEOVER", 0),
        "attempts_disputed": events.get("ATTEMPT_DISPUTED", 0),  # "nobody came": couriers reporting visits that didn't happen
        "calls": events.get("CALL_STARTED", 0),
        "calls_answered": events.get("CALL_ANSWERED", 0),
        "writeback_pending": writes.get("pending", 0) + writes.get("in_flight", 0),
        "writeback_failed": writes.get("failed", 0),
        "llm_calls": s.scalar(select(func.count()).select_from(LlmCall)),
        "cost_total_inr": round(total_cost, 2),
        "cost_per_rescued_inr": round(total_cost / len(rescued), 2) if rescued else None,
        "by_state": Counter(x.state for x in chats),
        "by_reason": by("reason_category"),
        "by_language": by("language"),
        "tms": {"down": any_breaker_open(), "limit": settings.tms_rpm, "calls_last_minute": tms_calls},
    }
