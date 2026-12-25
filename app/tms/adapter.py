"""The ONLY file that knows the TMS's paths and field names.

Written from the docs at TMS_BASE_URL "/" and checked call by call against the sandbox on 25 December 2026.
`python scripts/tms_doctor.py --write` repeats that check. The rest of the app works with the plain dicts from here.
"""
import re
import secrets
from math import ceil
from typing import Callable, Iterator

from app.security import sha
from app.tms.client import TMSClient, TMSError

NDR_PATH = "/v1/ndr"
SHIPMENT_PATH = "/v1/shipments/{awb}"
PINCODE_PATH = "/v1/pincodes/{pincode}"
WEBHOOKS_PATH = "/v1/webhooks"
TEST_PARCEL_PATH = "/v1/sandbox/ndr"
WRITE_PATHS = {  # our name for a change -> theirs
    "reattempt": "/v1/shipments/{awb}/reattempt",
    "address_update": "/v1/shipments/{awb}/address",
    "prepaid_switch": "/v1/shipments/{awb}/payment-mode",
    "rto": "/v1/shipments/{awb}/rto",
    "opt_out": "/v1/shipments/{awb}/opt-out",
}
PER_PAGE = 50  # the TMS never gives more on one page


# ----------------------------------------------------------------------------- writes
def build_write(action: str, awb: str, payload: dict) -> tuple[str, dict]:
    """-> (path, body)"""
    if action == "reattempt":
        body = {"date": payload["date"], "slot": payload["window"], "note": payload.get("note")}
    elif action == "address_update":
        body = {"line1": payload["address_line"], "landmark": payload.get("landmark"), "city": payload.get("city"), "pincode": payload["pincode"]}
    elif action == "prepaid_switch":
        body = {"mode": "prepaid"}
    elif action == "rto":
        body = {"reason": payload["reason"]}
    else:
        body = {}
    return WRITE_PATHS[action].format(awb=awb), {k: v for k, v in body.items() if v}  # without a city, the TMS keeps the old one


def write_action(client: TMSClient, action: str, awb: str, payload: dict, idempotency_key: str) -> dict:
    """-> the shipment after the change, without its timeline"""
    return client.write(*build_write(action, awb, payload), idempotency_key)


def is_applied(action: str, payload: dict, raw: dict) -> bool:
    """Does the shipment show this change already?"""
    if action == "reattempt":
        planned = raw.get("next_attempt") or {}
        return raw.get("status") == "REATTEMPT_SCHEDULED" and (planned.get("date"), planned.get("slot")) == (payload["date"], payload["window"])
    if action == "address_update":
        address = raw.get("address") or {}
        return [address.get(k) or "" for k in ("line1", "pincode", "landmark")] == [payload.get(k) or "" for k in ("address_line", "pincode", "landmark")]
    if action == "prepaid_switch":
        return str(raw.get("payment_mode")).startswith("PREPAID")  # PREPAID_PENDING until the customer has paid
    if action == "rto":
        return raw.get("status") == "RTO_CONFIRMED"
    return bool(raw.get("opted_out"))


# ----------------------------------------------------------------------------- reads
def normalize_event(raw: dict) -> dict:
    """One failed delivery."""
    return {"event_id": str(raw.get("ndr_id") or f"{raw.get('awb')}:{raw.get('attempt_no') or 1}"), "awb": str(raw.get("awb") or ""),
            "reason_code": str(raw.get("reason_code") or ""), "reason_text": str(raw.get("courier_remark") or ""),
            "attempt_no": raw.get("attempt_no"), "raw": raw}


def normalize_shipment(raw: dict, event: dict) -> dict:
    """The shipment as it is now. Who the customer is and what they ordered, the TMS only tells us in the NDR event."""
    told = event["raw"]
    customer, brand, items = told.get("customer") or {}, raw.get("brand") or told.get("brand") or "default", told.get("items") or []
    address = raw.get("address") or told.get("address") or {}
    return {
        "awb": raw.get("awb") or event["awb"], "brand_id": re.sub(r"\W+", "-", brand.lower()).strip("-")[:64], "brand_name": brand,
        "customer_name": customer.get("name"), "phone": customer.get("phone"), "language": customer.get("preferred_language"),
        "item": items[0].get("name") if items else None, "address": address, "pincode": address.get("pincode"), "city": address.get("city"),
        "cod_amount": raw.get("cod_amount"), "payment_mode": raw.get("payment_mode") or "COD", "opted_out": bool(raw.get("opted_out")), "raw": raw,
    }


def get_shipment(client: TMSClient, awb: str) -> dict:
    return client.get(SHIPMENT_PATH.format(awb=awb))


def get_event(client: TMSClient, awb: str) -> dict:
    """The latest failed delivery of a parcel. If the TMS has none, we get one without a reason: the chat then opens
    with the general "we couldn't complete your delivery" message."""
    events = client.get(NDR_PATH, {"awb": awb}).get("data") or [{"awb": awb, "ndr_id": f"{awb}:no-event"}]
    return normalize_event(max(events, key=lambda e: (e.get("attempt_no") or 0, e.get("attempted_at") or "")))


def get_ndr_for_awb(client: TMSClient, awb: str) -> tuple[dict, dict]:
    """-> (shipment, its latest failed delivery). An unknown AWB raises (404)."""
    raw = get_shipment(client, awb)
    event = get_event(client, awb)
    return normalize_shipment(raw, event), event


def list_ndr_events(client: TMSClient) -> Iterator[dict]:
    """Every open event, page by page, the oldest first."""
    page = 1
    while page:
        answer = client.get(NDR_PATH, {"status": "open", "page": page, "per_page": PER_PAGE})
        yield from map(normalize_event, answer.get("data") or [])
        page = answer.get("next_page")


def new_ndr_events(client: TMSClient, known: Callable[[list[str]], set[str]], limit: int) -> list[dict]:
    """The open events we haven't seen yet, the oldest first, `limit` at most.

    New events are added at the end of the list, so we read it backwards. One event that we know is no reason to stop:
    the webhook may have brought it and dropped the one before. 50 in a row are. Page numbers can't be remembered from
    one time to the next: events that are closed leave the list, and the others move up.
    """
    found: dict[str, dict] = {}
    known_in_a_row = 0
    total = client.get(NDR_PATH, {"status": "open", "page": 1, "per_page": 1}).get("total") or 0
    for page in range(ceil(total / PER_PAGE), 0, -1):
        answer = client.get(NDR_PATH, {"status": "open", "page": page, "per_page": PER_PAGE})
        events = {e["event_id"]: e for e in map(normalize_event, reversed(answer.get("data") or []))}
        seen = known(list(events))
        for event_id, event in events.items():
            known_in_a_row = known_in_a_row + 1 if event_id in seen else 0
            if event_id not in seen:
                found[event_id] = event
            if known_in_a_row == PER_PAGE or len(found) == limit:
                return list(found.values())[::-1]
    return list(found.values())[::-1]


def register_webhook(client: TMSClient, url: str) -> None:
    """From now on the TMS calls this address for every new failed delivery."""
    client.write(WEBHOOKS_PATH, {"url": url}, sha(url)[:32])


def create_test_parcel(client: TMSClient, reason_code: str, language: str | None) -> str:
    """The sandbox makes a new failed delivery for us. -> its AWB"""
    body = {"reason_code": reason_code, "customer_name": "Test Customer", **({"language": language} if language else {})}
    return client.write(TEST_PARCEL_PATH, body, secrets.token_hex(16))["awb"]


def check_serviceable(client: TMSClient, pincode: str) -> bool | None:
    """True / False from the TMS, or None if it is down."""
    try:
        return bool(client.get(PINCODE_PATH.format(pincode=pincode)).get("serviceable"))
    except TMSError:
        return None
