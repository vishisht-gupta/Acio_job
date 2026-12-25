"""Append-only per-shipment timeline (M4). Every meaningful event lands here."""
from sqlalchemy.orm import Session

from app.models import TimelineEvent


def add(s: Session, shipment_id: str | None, conversation_id: str | None, type_: str,
        actor: str = "system", **data) -> TimelineEvent:
    ev = TimelineEvent(shipment_id=shipment_id, conversation_id=conversation_id, type=type_, actor=actor, data=data)
    s.add(ev)
    return ev
