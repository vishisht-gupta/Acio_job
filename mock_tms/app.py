"""A local stand-in for Dellivery's TMS sandbox, used by the tests, the local demo and the demo TMS of the live link.

It behaves like the real sandbox did on 25 December 2026: the same paths, fields, error codes and rules (re-attempts
today to 3 days ahead, never on a Sunday; only some pincodes; nothing more after an opt-out). And it is as unreliable as
the brief says:
  - 30 requests a minute per API key (429 + Retry-After)
  - random 500s                               (CHAOS["error_rate"])
  - writes that SUCCEED but lose the response (CHAOS["lost_response_rate"])
One thing is worse than in the real one: it does NOT honour Idempotency-Key unless honour_keys is on. Our client must be
safe even then. More switches for tests: hide_writes (a shipment never shows what was written to it), write_delay (seconds).
MOCK_LOSE_ANSWER_FOR=<awb> loses the answer to every write for that parcel, for a predictable demo.
only_key: nobody else gets in. The app uses that when it runs this mock itself (app/tms/demo.py).
`/_ledger` lists every write that was really applied, so tests can count reschedules.

Run:  uvicorn mock_tms.app:app --port 9000
"""
import os
import random
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse

IST = timezone(timedelta(hours=5, minutes=30))
CHAOS = {
    "error_rate": float(os.getenv("MOCK_ERROR_RATE", "0.1")),
    "lost_response_rate": float(os.getenv("MOCK_LOST_RESPONSE_RATE", "0.1")),
    "rpm": int(os.getenv("MOCK_RPM", "30")),
    "hide_writes": False, "honour_keys": False, "write_delay": 0.0,
    "lose_answer_for": os.getenv("MOCK_LOSE_ANSWER_FOR"), "only_key": None,
}
DOCS = """Dellivery TMS API (local mock of the sandbox)
Auth: Authorization: Bearer <key>. Get a key: POST /v1/sandbox/tenants {"name"}.
GET  /v1/ndr?status=open|closed&page=1&per_page=50     NDR events, paginated (next_page null at the end); ?awb= for one
GET  /v1/shipments/{awb}                                shipment, status and timeline
POST /v1/shipments/{awb}/reattempt  {"date":"YYYY-MM-DD","slot":"morning|afternoon|evening","note"}
POST /v1/shipments/{awb}/address    {"line1","landmark","city","pincode"}
POST /v1/shipments/{awb}/payment-mode {"mode":"prepaid"}
POST /v1/shipments/{awb}/rto        {"reason"}
POST /v1/shipments/{awb}/opt-out    {}
GET  /v1/pincodes/{pincode}         serviceability
POST /v1/webhooks {"url"}           receive ndr.created events
POST /v1/sandbox/ndr {"reason_code","language","customer_name"}  create a fresh NDR for testing
"""

REASONS = {  # code, what the courier wrote
    "unreachable": ("CUSTOMER_NOT_REACHABLE", "Phone switched off, no answer at door"),
    "address": ("ADDRESS_ISSUE", "Address incomplete, house number missing"),
    "not ordered": ("CUSTOMER_REFUSED", "Customer says not ordered"),
    "refused": ("CUSTOMER_REFUSED", "Refused at door"),
    "no cash": ("COD_NOT_READY", "Customer did not have cash"),
    "later": ("FUTURE_DELIVERY_REQUESTED", "Customer asked to come later"),
}
PEOPLE = [  # name, city, pincode, language
    ("Rahul Sharma", "Delhi", "110017", None),  # the TMS doesn't know everybody's language
    ("Priya Iyer", "Chennai", "600040", "ta"),
    ("Amit Verma", "Lucknow", "226010", "hi"),
    ("Sneha Rao", "Bengaluru", "560034", "en"),
]
BRANDS = ["Acme Beauty", "Urban Threads"]
PRODUCTS = ["Kurta", "Face wash", "Trimmer", "Pillow", "Cotton T-shirt"]


def _seed() -> list[dict]:
    """DLV100000 to DLV100059 repeat four cases (unreachable, address, not ordered, refused; only 56 has no cash).
    The newest twelve have every case twice."""
    rnd, events = random.Random(42), []
    kinds = ["unreachable", "address", "not ordered", "refused"] * 15 + ["no cash", "later", "unreachable", "address", "not ordered", "refused"] * 2
    kinds[56] = "no cash"
    for i, kind in enumerate(kinds):
        name, city, pin, language = PEOPLE[i % len(PEOPLE)]
        code, remark = REASONS[kind]
        events.append({
            "ndr_id": f"NDR-{i + 1:05d}", "awb": f"DLV{100000 + i}", "brand": BRANDS[i % 2], "reason_code": code, "courier_remark": remark,
            "attempt_no": 1, "attempted_at": f"2026-12-20T10:{i % 60:02d}:00.000Z", "payment_mode": "COD", "cod_amount": 499 + 100 * (i % 7),
            "customer": {"name": name, "phone": f"98{rnd.randint(10000000, 99999999)}", "preferred_language": language},
            "address": {"line1": f"{i + 1}, Some Street", "city": city, "pincode": pin},
            "items": [{"sku": f"SKU{1000 + i}", "name": PRODUCTS[i % len(PRODUCTS)], "qty": 1}]})
    return events


SEED = _seed()


def _shipment(event: dict) -> dict:
    return {"awb": event["awb"], "brand": event["brand"], "status": "NDR", "payment_mode": event["payment_mode"], "cod_amount": event["cod_amount"],
            "address": deepcopy(event["address"]), "next_attempt": None, "opted_out": False,
            "timeline": [{"at": event["attempted_at"], "event": "DELIVERY_FAILED", "detail": event["reason_code"]}]}


def today() -> date:
    return datetime.now(IST).date()


class Tenant:
    def __init__(self):
        self.events = deepcopy(SEED)
        self.shipments = {e["awb"]: _shipment(e) for e in SEED}
        self.ledger: list[dict] = []
        self.calls: deque = deque()

    def add(self, event: dict):
        self.events.append(event)
        self.shipments[event["awb"]] = _shipment(event)

    def is_open(self, event: dict) -> bool:
        return self.shipments[event["awb"]]["status"] == "NDR"


tenants: dict[str, Tenant] = defaultdict(Tenant)
lock = threading.Lock()
app = FastAPI(title="Mock Dellivery TMS")


def reset(error_rate=0.0, lost_response_rate=0.0, rpm=0):
    with lock:
        tenants.clear()
        CHAOS.update(error_rate=error_rate, lost_response_rate=lost_response_rate, rpm=rpm, hide_writes=False, honour_keys=False,
                     write_delay=0.0, lose_answer_for=None, only_key=None)


def start_over(key: str, awb: str):
    """Put one parcel back to how it was before anybody wrote to it."""
    t = tenants[key]
    with lock:
        t.shipments.update({awb: _shipment(e) for e in SEED if e["awb"] == awb})
        t.ledger = [e for e in t.ledger if e["awb"] != awb]


# --------------------------------------------------------------------------- errors, keys, limits
class Refused(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


@app.exception_handler(Refused)
def refused(request: Request, e: Refused):
    return JSONResponse({"error": {"code": e.code, "message": e.message}}, status_code=e.status)


def _key(request: Request) -> str:
    k = request.headers.get("authorization", "").replace("Bearer ", "") or request.query_params.get("api_key")  # so that a browser can open /_ledger
    if not k or CHAOS["only_key"] not in (None, k):
        raise Refused(401, "UNAUTHORIZED", "Missing or invalid API key")
    return k


def _gate(request: Request) -> Tenant:
    t = tenants[_key(request)]
    if CHAOS["rpm"]:
        now = time.monotonic()
        with lock:
            while t.calls and now - t.calls[0] > 60:
                t.calls.popleft()
            if len(t.calls) >= CHAOS["rpm"]:
                raise HTTPException(429, "rate limited", headers={"Retry-After": str(int(60 - (now - t.calls[0])) + 1)})
            t.calls.append(now)
    if random.random() < CHAOS["error_rate"]:
        raise HTTPException(500, "random failure")
    return t


def _find(t: Tenant, awb: str) -> dict:
    if awb not in t.shipments:
        raise Refused(404, "NOT_FOUND", "No such shipment")
    return t.shipments[awb]


# --------------------------------------------------------------------------- reads
@app.get("/", response_class=PlainTextResponse)
def docs():
    return DOCS


@app.post("/v1/sandbox/tenants", status_code=201)
def create_tenant():
    return {"tenant_id": "t" + secrets.token_hex(4), "api_key": CHAOS["only_key"] or "tms_" + secrets.token_hex(16), "ndr_events": len(SEED)}


@app.get("/v1/ndr")
def list_events(request: Request, status: str = "open", page: int = 1, per_page: int = 50, awb: str | None = None):
    t = _gate(request)
    if awb:
        found = [{**e, "status": "open" if t.is_open(e) else "closed"} for e in t.events if e["awb"] == awb]
        return {"data": found, "page": 1, "per_page": 1, "total": len(found), "next_page": None}
    events = [e for e in t.events if status == ("open" if t.is_open(e) else "closed")]
    per_page = min(per_page, 50)
    end = page * per_page
    return {"data": events[end - per_page:end], "page": page, "per_page": per_page, "total": len(events), "next_page": page + 1 if end < len(events) else None}


@app.get("/v1/shipments/{awb}")
def get_shipment(awb: str, request: Request):
    t = _gate(request)
    shipment = _find(t, awb)
    return _shipment(next(e for e in t.events if e["awb"] == awb)) if CHAOS["hide_writes"] else shipment


def _serviceable(pincode: str) -> bool:
    """The real sandbox delivers to 010-099 in ten sorting districts. So 560034 is fine, and 560100 is not."""
    return pincode[:3] in {"110", "226", "302", "400", "411", "500", "560", "600", "641", "800"} and "010" <= pincode[3:] <= "099"


@app.get("/v1/pincodes/{pincode}")
def check_pincode(pincode: str, request: Request):
    _gate(request)
    return {"pincode": pincode, "serviceable": len(pincode) == 6 and _serviceable(pincode), "valid": bool(re.fullmatch(r"[1-9]\d{5}", pincode))}


# --------------------------------------------------------------------------- writes
def _apply(request: Request, awb: str, action: str, body: dict, change, event: str, detail: str) -> JSONResponse:
    t = _gate(request)
    shipment = _find(t, awb)
    key = request.headers.get("idempotency-key")
    if shipment["opted_out"] and action != "opt_out":
        raise Refused(409, "OPTED_OUT", "Customer opted out of messages")
    time.sleep(CHAOS["write_delay"])
    with lock:
        if not (CHAOS["honour_keys"] and any(e["idempotency_key"] == key for e in t.ledger)):
            shipment.update(change)
            shipment["timeline"].append({"at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "event": event, "detail": detail})
            t.ledger.append({"awb": awb, "action": action, "idempotency_key": key, "body": body})
    if random.random() < CHAOS["lost_response_rate"] or awb == CHAOS["lose_answer_for"]:
        # the write happened, but the client never hears about it
        return JSONResponse({"error": {"code": "TIMEOUT", "message": "Upstream timed out"}}, status_code=504)
    return JSONResponse({k: shipment.get(k) for k in ("awb", "status", "next_attempt", "address", "payment_mode", "payment_link", "opted_out")})


@app.post("/v1/shipments/{awb}/reattempt")
async def reattempt(awb: str, request: Request):
    body = await request.json()
    first, last = today(), today() + timedelta(days=3)
    if body.get("slot") not in ("morning", "afternoon", "evening"):
        raise Refused(422, "BAD_SLOT", "slot must be morning, afternoon or evening")
    if not first.isoformat() <= str(body.get("date")) <= last.isoformat():
        raise Refused(422, "BAD_DATE", f"date must be between {first} and {last}")
    if date.fromisoformat(body["date"]).weekday() == 6:
        raise Refused(422, "SUNDAY", "No deliveries on Sunday")
    change = {"next_attempt": {"date": body["date"], "slot": body["slot"]}, "status": "REATTEMPT_SCHEDULED"}
    return _apply(request, awb, "reattempt", body, change, "REATTEMPT_SCHEDULED", f"{body['date']} {body['slot']}" + (f": {body['note']}" if body.get("note") else ""))


@app.post("/v1/shipments/{awb}/address")
async def address(awb: str, request: Request):
    body = await request.json()
    pincode = str(body.get("pincode") or "")
    if not body.get("line1"):
        raise Refused(422, "BAD_ADDRESS", "line1 is required")
    if not re.fullmatch(r"\d{6}", pincode):
        raise Refused(422, "BAD_PINCODE", "pincode must be 6 digits")
    if not _serviceable(pincode):
        raise Refused(422, "NOT_SERVICEABLE", "We do not deliver to this pincode")
    old = tenants[_key(request)].shipments.get(awb, {}).get("address", {})
    new = {"line1": body["line1"], "landmark": body.get("landmark"), "city": body.get("city") or old.get("city"), "pincode": pincode}
    return _apply(request, awb, "address_update", body, {"address": new}, "ADDRESS_UPDATED", f"{body['line1']}, {pincode}")


@app.post("/v1/shipments/{awb}/payment-mode")
async def payment_mode(awb: str, request: Request):
    body = await request.json()
    if body.get("mode") != "prepaid":
        raise Refused(422, "BAD_MODE", "Only prepaid is supported")
    link = f"https://pay.dellivery.example/{awb}"
    return _apply(request, awb, "prepaid_switch", body, {"payment_mode": "PREPAID_PENDING", "payment_link": link}, "PAYMENT_LINK_SENT", link)


@app.post("/v1/shipments/{awb}/rto")
async def rto(awb: str, request: Request):
    body = await request.json()
    return _apply(request, awb, "rto", body, {"status": "RTO_CONFIRMED", "next_attempt": None}, "RTO_CONFIRMED", str(body.get("reason") or ""))


@app.post("/v1/shipments/{awb}/opt-out")
async def opt_out(awb: str, request: Request):
    return _apply(request, awb, "opt_out", {}, {"opted_out": True}, "CUSTOMER_OPTED_OUT", "")


@app.post("/v1/webhooks")
async def webhooks(request: Request):
    _gate(request)
    return {"url": (await request.json()).get("url")}


@app.post("/v1/sandbox/ndr", status_code=201)
async def create_ndr(request: Request):
    t, body = _gate(request), await request.json()
    n = secrets.token_hex(4).upper()  # like the real one, it always says "Phone switched off", whatever the reason is
    event = deepcopy(SEED[0]) | {"ndr_id": f"NDRS{n}", "awb": f"DLVS{n}", "reason_code": body.get("reason_code") or "CUSTOMER_NOT_REACHABLE",
                                 "attempted_at": datetime.now(timezone.utc).isoformat()}
    event["customer"] |= {"name": body.get("customer_name") or event["customer"]["name"], "preferred_language": body.get("language")}
    with lock:
        t.add(event)
    return event


@app.get("/_ledger")
def ledger(request: Request):
    return tenants[_key(request)].ledger
