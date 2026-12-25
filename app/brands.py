"""Per-brand configuration (G2): tone, allowed actions, languages, reschedule window."""
import json
import os

from sqlalchemy.orm import Session

from app.db import insert_ignore
from app.models import Brand

DEFAULT_CONFIG = {
    "display_name": None,
    "tone": "friendly",                 # friendly | formal (formal drops emojis)
    "allowed_actions": ["reattempt", "address_update", "rto", "prepaid_switch"],
    "languages": ["en", "hinglish", "hi", "ta"],
    "default_language": "en",
    "default_window": "evening",        # proposed when the customer leaves the time to us
    "max_reschedule_days": 7,
    "voice_call": True,                 # call customers who answer neither the first message nor the reminder
}


def merged(config: dict | None) -> dict:
    out = dict(DEFAULT_CONFIG)
    out.update(config or {})
    return out


def get_config(s: Session, brand_id: str | None, brand_name: str | None = None) -> dict:
    brand_id = brand_id or "default"
    b = s.get(Brand, brand_id)
    if b is None:  # a brand we have never seen: start it with the defaults
        insert_ignore(s, Brand, id=brand_id, name=brand_name or brand_id, config={})
        b = s.get(Brand, brand_id)
    cfg = merged(b.config)
    cfg["display_name"] = cfg.get("display_name") or b.name
    return cfg


def seed(s: Session, path: str | None = None):
    path = path or os.path.join(os.path.dirname(__file__), "..", "data", "brands.json")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for item in json.load(f):
            b = s.get(Brand, item["id"])
            if b is None:
                s.add(Brand(id=item["id"], name=item.get("name", item["id"]), config=item.get("config", {})))
    s.commit()
