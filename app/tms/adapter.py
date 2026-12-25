"""The ONLY file that knows the TMS's paths and field names.

!!! The paths and body fields marked GUESS were written without seeing the sandbox docs.
!!! Run `python scripts/tms_doctor.py`, compare with the docs at TMS_BASE_URL "/", and fix them here.

Everything else in the app works with the plain dicts returned from this file. The readers look
for several likely key names, so small differences in the payload don't break us.
"""
import re
import threading
import time
from typing import Any

from app.security import sha
from app.tms.client import TMSClient, TMSError, TMSPermanentError

# ----------------------------------------------------------------------------- GUESS: paths and values
NDR_EVENTS_PATH = "/v1/ndr-events"
SHIPMENT_PATH = "/v1/shipments/{awb}"
REATTEMPT_PATH = "/v1/shipments/{awb}/reattempt"
ADDRESS_PATH = "/v1/shipments/{awb}/address"
RTO_PATH = "/v1/shipments/{awb}/rto"
PAYMENT_MODE_PATH = "/v1/shipments/{awb}/payment-mode"
SERVICEABILITY_PATH = "/v1/serviceability/{pincode}"
CURSOR_PARAM = "cursor"
SLOT_VALUES = {"morning": "morning", "afternoon": "afternoon", "evening": "evening"}  # ours -> theirs


def build_write(action: str, awb: str, payload: dict) -> tuple[str, str, dict]:  # GUESS: bodies
    if action == "reattempt":
        body = {"date": payload["date"], "slot": SLOT_VALUES[payload["window"]]}
        if payload.get("note"):
            body["notes"] = payload["note"]
        return "POST", REATTEMPT_PATH.format(awb=awb), body
    if action == "address_update":
        return "POST", ADDRESS_PATH.format(awb=awb), {
            "address_line": payload["address_line"], "pincode": payload["pincode"], "landmark": payload.get("landmark")}
    if action == "rto":
        return "POST", RTO_PATH.format(awb=awb), {"reason": payload.get("reason", "customer_declined")}
    if action == "prepaid_switch":
        return "POST", PAYMENT_MODE_PATH.format(awb=awb), {"payment_mode": "PREPAID"}
    raise ValueError(f"unknown action {action}")


def write_action(client: TMSClient, action: str, awb: str, payload: dict, idempotency_key: str):
    return client.write(*build_write(action, awb, payload), idempotency_key)


# ----------------------------------------------------------------------------- reading any JSON shape
LIST_KEYS = ("data", "items", "events", "results", "ndr_events", "records")
CURSOR_KEYS = ("next_cursor", "nextCursor", "next", "cursor_next")
EMPTY = (None, "", [], {})


def pick(d: Any, *keys: str, default=None):
    """First non-empty value for any of `keys`, also looking one level down."""
    if not isinstance(d, dict):
        return default
    for level in [d, *[v for v in d.values() if isinstance(v, dict)]]:
        for k in keys:
            if level.get(k) not in EMPTY:
                return level[k]
    return default


def parse_page(data: Any, page: int) -> tuple[list[dict], str | None, bool]:
    """-> (items, next_cursor, has_more) for cursor-style and page-number-style responses."""
    if isinstance(data, list):
        return data, None, False
    items = next((data[k] for k in LIST_KEYS if isinstance(data.get(k), list)), [])
    meta = data.get("pagination") or data.get("meta") or data.get("page_info") or {}
    next_cursor = None
    for src in (data, meta):
        v = next((src[k] for k in CURSOR_KEYS if isinstance(src.get(k), (str, int)) and str(src[k])), None)
        if v is not None:
            v = str(v)
            next_cursor = v.split("cursor=", 1)[1].split("&", 1)[0] if "cursor=" in v else (None if v.startswith("http") else v)
        if next_cursor:
            break
    total_pages = data.get("total_pages") or meta.get("total_pages")
    has_more = page < int(total_pages) if total_pages else bool(data.get("has_more") or meta.get("has_more"))
    return items, next_cursor, has_more


def _name_of(v: Any) -> Any:
    return pick(v, "id", "code", "slug", "name") if isinstance(v, dict) else v


def normalize_event(raw: dict) -> dict:
    awb = str(pick(raw, "awb", "awb_number", "awbNumber", "tracking_number", "shipment_id", default=""))
    attempt = pick(raw, "attempt_no", "attempt", "attempt_number", "attempts")
    event_id = pick(raw, "event_id", "ndr_id", "id", "eventId")
    return {
        "event_id": str(event_id or f"{awb}:{attempt or 1}"), "awb": awb,
        "reason_code": str(pick(raw, "reason_code", "ndr_reason_code", "reasonCode", "ndr_reason", "failure_reason", "code", "reason", default="")),
        "reason_text": str(pick(raw, "reason_text", "reason_description", "remarks", "description", "reason", default="")),
        "attempt_no": attempt, "raw": raw,
    }


def normalize_shipment(raw: dict) -> dict:
    customer = raw.get("customer") or raw.get("consignee") or {}
    customer = customer if isinstance(customer, dict) else {"name": str(customer)}
    addr = raw.get("address") or raw.get("delivery_address") or raw.get("shipping_address") or customer.get("address") or {}
    addr = addr if isinstance(addr, dict) else {"line1": str(addr)}
    try:
        amount = float(pick(raw, "cod_amount", "codAmount", "amount", "order_value", "collectable_amount"))
    except (TypeError, ValueError):
        amount = None
    brand = raw.get("brand") or raw.get("merchant") or raw.get("seller") or {}
    return {
        "awb": str(pick(raw, "awb", "awb_number", "tracking_number", default="")),
        "brand_id": str(raw.get("brand_id") or _name_of(brand) or pick(raw, "merchant_id", "client_id", "seller_id", default="default"))[:64],
        "brand_name": raw.get("brand_name") or (brand.get("name") if isinstance(brand, dict) else None) or pick(raw, "merchant_name", "seller_name"),
        "order_ref": pick(raw, "order_id", "order_ref", "order_number", "orderId"),
        "customer_name": pick(customer, "name", "full_name") or pick(raw, "customer_name", "consignee_name", "name"),
        "phone": pick(customer, "phone", "mobile", "phone_number") or pick(raw, "phone", "customer_phone", "mobile"),
        "address": addr,
        "pincode": str(pick(addr, "pincode", "pin", "postal_code", "zip") or pick(raw, "pincode") or ""),
        "city": pick(addr, "city", "district") or pick(raw, "city"),
        "state": pick(addr, "state") or pick(raw, "state"),
        "cod_amount": amount,
        "payment_mode": pick(raw, "payment_mode", "paymentMode", "payment_type", default="COD"),
        "language": pick(raw, "preferred_language", "language", "customer_language"),
        "raw": raw,
    }


# ----------------------------------------------------------------------------- reads
def list_ndr_events(client: TMSClient, start_cursor: str | None = None, on_page=None, params: dict | None = None):
    for raw in client.paginate(NDR_EVENTS_PATH, params=params, start_cursor=start_cursor, on_page=on_page):
        yield normalize_event(raw)


def _unwrap(data: Any) -> Any:
    for wrapper in ("data", "shipment"):
        if isinstance(data, dict) and isinstance(data.get(wrapper), dict):
            data = data[wrapper]
    return data


def get_shipment(client: TMSClient, awb: str) -> dict:
    return normalize_shipment(_unwrap(client.get(SHIPMENT_PATH.format(awb=awb))))


def shipment_in(answer: Any, awb: str, known: dict) -> dict | None:
    """Many APIs answer a write with the updated shipment. If this one does, we save a read."""
    data = _unwrap(answer)
    same = isinstance(data, dict) and normalize_shipment(data)["awb"] == awb and set(known) <= set(data)
    return data if same else None


def latest(events: list[dict]) -> dict:
    """Highest attempt number, then the newest timestamp. Don't trust the order of the list."""
    def key(ev):
        attempt = str(ev["attempt_no"] or "")
        return int(attempt) if attempt.isdigit() else 0, str(pick(ev["raw"], "created_at", "occurred_at", "event_time", "timestamp", "date", default=""))
    return max(events, key=key)


_all_events: dict[str, tuple[float, dict]] = {}  # key_ref -> (when, {awb: latest event})
_all_events_lock = threading.Lock()


def _event_from_full_list(client: TMSClient, awb: str) -> dict | None:
    """Fallback when the TMS ignores ?awb=. Read the whole list once, then answer from memory for 10 minutes."""
    with _all_events_lock:
        when, by_awb = _all_events.get(client.key_ref, (0.0, {}))
        if not by_awb or time.monotonic() - when > 600:
            by_awb = {}
            for ev in list_ndr_events(client):
                by_awb[ev["awb"]] = latest([ev, by_awb[ev["awb"]]]) if ev["awb"] in by_awb else ev
            _all_events[client.key_ref] = (time.monotonic(), by_awb)
        return by_awb.get(awb)


def get_ndr_for_awb(client: TMSClient, awb: str) -> tuple[dict, dict]:
    """A shipment and its latest failed delivery (used by the eval hook and the console).

    An unknown AWB raises (404). A missing NDR event does not: we then open with the general
    "we couldn't complete your delivery" message instead of refusing to help.
    """
    shipment = get_shipment(client, awb)
    raw = shipment["raw"]
    embedded = raw.get("ndr") or raw.get("latest_ndr") or raw.get("last_ndr") or raw.get("ndr_events")
    embedded = [embedded] if isinstance(embedded, dict) else embedded
    if isinstance(embedded, list) and embedded and all(isinstance(e, dict) for e in embedded):
        return shipment, latest([normalize_event({**e, "awb": awb}) for e in embedded])
    try:
        items, _, _ = parse_page(client.get(NDR_EVENTS_PATH, {"awb": awb, "limit": 100}), 1)
        mine = [ev for ev in map(normalize_event, items) if ev["awb"] == awb]
        if mine:
            return shipment, latest(mine)
        if items and (ev := _event_from_full_list(client, awb)):  # other AWBs came back: the filter was ignored
            return shipment, ev
    except TMSPermanentError:
        pass
    return shipment, normalize_event({**{k: v for k, v in raw.items() if "reason" in k or k == "remarks"}, "awb": awb, "event_id": f"{awb}:no-event"})


_no_serviceability_endpoint = [False]


def check_serviceable(client: TMSClient, pincode: str) -> bool | None:
    """True / False from the TMS, or None if it can't tell us (no such endpoint, or it is down)."""
    if _no_serviceability_endpoint[0]:
        return None
    try:
        v = pick(client.get(SERVICEABILITY_PATH.format(pincode=pincode)), "serviceable", "is_serviceable", "deliverable")
        return None if v is None else bool(v)
    except TMSPermanentError as e:
        if e.status == 404 and "pincode" not in str(e.body or "").lower():
            _no_serviceability_endpoint[0] = True  # don't spend rate limit on it again
        return None
    except TMSError:
        return None


# ----------------------------------------------------------------------------- did our write happen?
APPLIED, UNCHANGED, UNCLEAR = "applied", "unchanged", "unclear"
VOLATILE = re.compile(r"request_?id|trace_?id|server_?time|fetched_?at|generated_?at|(^|\.)now$", re.I)
WHERE = {  # which keys of a shipment show each kind of change
    "reattempt": re.compile(r"re_?attempt|next_?attempt|re_?schedul|scheduled", re.I),
    "address_update": re.compile(r"address|consignee|pin_?code", re.I),
    "rto": re.compile(r"status|(^|\.)(is_)?rto(_(requested|initiated|at|date|flag))?$", re.I),  # not rto_address
    "prepaid_switch": re.compile(r"payment", re.I),
}
RETURNING = re.compile(r"rto|return", re.I)
PAID_ONLINE = {"prepaid", "online", "paid"}


def flatten(data: Any, path: str = "") -> dict[str, str]:
    """{"reattempt": {"date": "2026-12-24"}} -> {"reattempt.date": "2026-12-24"}"""
    if isinstance(data, dict):
        return {k: v for key, val in data.items() for k, v in flatten(val, f"{path}.{key}" if path else str(key)).items()}
    if isinstance(data, list):
        return {k: v for i, val in enumerate(data) for k, v in flatten(val, f"{path}.{i}").items()}
    return {} if VOLATILE.search(path) else {path: "" if data is None else str(data)}


def fingerprint(raw: dict) -> dict[str, str]:
    """How a shipment looks right now, as short hashes: enough to spot changes, no personal data stored."""
    return {path: sha(value)[:10] for path, value in flatten(raw).items()}


def _squash(text: str) -> str:
    return re.sub(r"\W+", "", text.lower())


def _has_date(value: str, iso: str) -> bool:
    y, m, d = iso.split("-")
    return iso in value or any(f"{d}{sep}{m}{sep}{y}" in value for sep in "-/.")


def is_applied(action: str, payload: dict, raw: dict) -> bool:
    """Does the shipment show this change, in a field where we expect it?"""
    fields = {p: v for p, v in flatten(raw).items() if WHERE[action].search(p)}
    values = list(fields.values())
    if action == "reattempt":
        slots = {v.lower() for v in values} & {v.lower() for v in SLOT_VALUES.values()}
        return any(_has_date(v, payload["date"]) for v in values) and (not slots or SLOT_VALUES[payload["window"]].lower() in slots)
    if action == "address_update":
        wanted = [payload["pincode"], payload["address_line"], payload.get("landmark") or ""]
        return all(any(_squash(w) in _squash(v) for v in values) for w in wanted)
    if action == "rto":
        return any(RETURNING.search(v) if "status" in p.lower() else v.lower() not in ("", "false", "0", "no") for p, v in fields.items())
    return any(v.lower() in PAID_ONLINE for v in values)


def _newly_shows(action: str, payload: dict, changed: dict[str, str], now: dict[str, str]) -> bool:
    """The same question without relying on key names: did a value we sent appear since the snapshot?"""
    new = list(changed.values())
    if action == "reattempt":
        if any(_has_date(v, payload["date"]) for v in new):
            return True
        return SLOT_VALUES[payload["window"]] in new and any(_has_date(v, payload["date"]) for v in now.values())
    if action == "address_update":
        return any(_squash(payload["address_line"]) in _squash(v) for v in new)
    if action == "rto":
        return any(RETURNING.search(v) for v in new)
    return any(v.lower() in PAID_ONLINE for v in new)


def compare(action: str, payload: dict, before: dict[str, str], raw: dict) -> str:
    """After a write with no clear answer: compare the shipment with its fingerprint from before the write.

    applied    it shows what we asked for
    unchanged  exactly as before: the write probably didn't happen
    unclear    something changed, but not to what we asked for
    """
    now = flatten(raw)
    changed = {p: v for p, v in now.items() if before.get(p) != sha(v)[:10]}
    if is_applied(action, payload, raw) or _newly_shows(action, payload, changed, now):
        return APPLIED
    return UNCLEAR if changed or set(before) - set(now) else UNCHANGED
