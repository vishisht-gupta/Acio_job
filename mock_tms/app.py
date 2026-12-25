"""A hostile local stand-in for Dellivery's TMS sandbox, used by tests and local dev.

It reproduces what the brief warns about:
  - 30 requests/min per API key (429 + Retry-After)
  - random 500s                               (CHAOS["error_rate"])
  - writes that SUCCEED but lose the response (CHAOS["lost_response_rate"])
  - pagination with a cursor
It does NOT honour Idempotency-Key by default, on purpose: our client must be safe even then.
More switches for tests: hide_writes (a shipment never shows what was written to it), honour_keys (a
repeated Idempotency-Key does nothing), ignore_awb_filter (?awb= has no effect), write_delay (seconds).
MOCK_LOSE_ANSWER_FOR=<awb> loses the answer to the first write for that parcel, for a predictable demo.
`/_ledger` lists every write that was really applied, so tests can count reschedules.

Run:  uvicorn mock_tms.app:app --port 9000
"""
import json
import os
import random
import secrets
import threading
import time
from collections import defaultdict, deque
from copy import deepcopy

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

CHAOS = {
    "error_rate": float(os.getenv("MOCK_ERROR_RATE", "0.1")),
    "lost_response_rate": float(os.getenv("MOCK_LOST_RESPONSE_RATE", "0.1")),
    "rpm": int(os.getenv("MOCK_RPM", "30")),
    "hide_writes": False, "honour_keys": False, "ignore_awb_filter": False, "write_delay": 0.0,
    "lose_answer_for": os.getenv("MOCK_LOSE_ANSWER_FOR"),
}

REASONS = [
    ("CUSTOMER_UNREACHABLE", "Customer not reachable on phone"),
    ("ADDRESS_INCOMPLETE", "Address incomplete / not found"),
    ("NOT_ORDERED", "Customer says not ordered"),
    ("REFUSED", "Customer refused delivery - COD not ready"),
]
PEOPLE = [
    ("Rahul Sharma", "Delhi", "Delhi", "110017", "hinglish"),
    ("Priya Iyer", "Chennai", "Tamil Nadu", "600040", "ta"),
    ("Amit Verma", "Lucknow", "Uttar Pradesh", "226010", "hi"),
    ("Sneha Rao", "Bengaluru", "Karnataka", "560034", "en"),
]


def _seed(n: int = 60) -> tuple[dict, list]:
    shipments, events = {}, []
    rnd = random.Random(42)
    for i in range(n):
        awb = f"DLV{100000 + i}"
        name, city, state, pin, lang = PEOPLE[i % len(PEOPLE)]
        code, text = REASONS[i % len(REASONS)]
        shipments[awb] = {
            "awb": awb, "order_id": f"ORD-{5000 + i}", "brand_id": ["acme-beauty", "urban-threads"][i % 2],
            "brand_name": ["Acme Beauty", "Urban Threads"][i % 2],
            "customer": {"name": name, "phone": f"98{rnd.randint(10000000, 99999999)}"},
            "address": {"line1": f"{i + 1}, Some Street", "city": city, "state": state, "pincode": pin},
            "payment_mode": "COD", "cod_amount": 499 + 100 * (i % 7), "status": "NDR",
            "preferred_language": lang, "reattempt": None,
        }
        events.append({"event_id": f"NDR-{i + 1:05d}", "awb": awb, "reason_code": code, "reason_text": text,
                       "attempt_no": 1, "created_at": f"2026-12-20T10:{i % 60:02d}:00Z"})
    return shipments, events


def _load_dataset() -> tuple[dict, list] | None:
    path = os.getenv("MOCK_TMS_EVENTS_FILE")
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        text = f.read().strip()
    rows = json.loads(text) if text.startswith("[") else [json.loads(l) for l in text.splitlines() if l.strip()]
    shipments, events = {}, []
    for i, r in enumerate(rows):
        awb = str(r.get("awb") or r.get("awb_number"))
        shipments.setdefault(awb, {**r, "awb": awb, "status": "NDR", "reattempt": None})
        events.append({"event_id": str(r.get("event_id") or r.get("id") or f"NDR-{i}"), "awb": awb,
                       "reason_code": r.get("reason_code") or r.get("reason"), "reason_text": r.get("reason_text", ""),
                       "attempt_no": r.get("attempt_no", 1)})
    return shipments, events


SEED = _load_dataset() or _seed()


class Tenant:
    def __init__(self):
        self.shipments = deepcopy(SEED[0])
        self.events = deepcopy(SEED[1])
        self.ledger: list[dict] = []
        self.calls: deque = deque()


tenants: dict[str, Tenant] = defaultdict(Tenant)
lock = threading.Lock()
app = FastAPI(title="Mock Dellivery TMS")


def reset(error_rate=0.0, lost_response_rate=0.0, rpm=0):
    with lock:
        tenants.clear()
        CHAOS.update(error_rate=error_rate, lost_response_rate=lost_response_rate, rpm=rpm,
                     hide_writes=False, honour_keys=False, ignore_awb_filter=False, write_delay=0.0)


def _key(request: Request) -> str:
    k = request.headers.get("x-api-key") or request.headers.get("authorization", "").replace("Bearer ", "")
    if not k:
        raise HTTPException(401, "missing api key")
    return k


def _gate(request: Request) -> Tenant:
    key = _key(request)
    t = tenants[key]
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


@app.post("/v1/sandbox/tenants")
def create_tenant():
    return {"api_key": "sk_test_" + secrets.token_hex(12)}


@app.get("/v1/ndr-events")
def list_events(request: Request, cursor: str | None = None, limit: int = 50, awb: str | None = None):
    t = _gate(request)
    events = [e for e in t.events if awb is None or CHAOS["ignore_awb_filter"] or e["awb"] == awb]
    start = int(cursor or 0)
    page = events[start:start + min(limit, 100)]
    nxt = start + len(page)
    return {"data": page, "next_cursor": str(nxt) if nxt < len(events) else None}


@app.get("/v1/shipments/{awb}")
def get_shipment(awb: str, request: Request):
    t = _gate(request)
    shp = t.shipments.get(awb)
    if not shp:
        raise HTTPException(404, "shipment not found")
    return deepcopy(SEED[0][awb]) if CHAOS["hide_writes"] else shp


def _apply(request: Request, awb: str, action: str, body: dict, change) -> JSONResponse:
    t = _gate(request)
    shp = t.shipments.get(awb)
    if not shp:
        raise HTTPException(404, "shipment not found")
    key = request.headers.get("idempotency-key")
    time.sleep(CHAOS["write_delay"])
    with lock:
        if not (CHAOS["honour_keys"] and any(e["idempotency_key"] == key for e in t.ledger)):
            change(shp)
            t.ledger.append({"awb": awb, "action": action, "idempotency_key": key, "body": body})
        first_write = sum(e["awb"] == awb for e in t.ledger) == 1
    if random.random() < CHAOS["lost_response_rate"] or (first_write and awb == CHAOS["lose_answer_for"]):
        # the write happened, but the client never hears about it
        return JSONResponse({"error": "gateway timeout"}, status_code=504)
    return JSONResponse({"ok": True, "shipment": shp})


@app.post("/v1/shipments/{awb}/reattempt")
async def reattempt(awb: str, request: Request):
    body = await request.json()
    if not body.get("date") or body.get("slot") not in ("morning", "afternoon", "evening"):
        raise HTTPException(422, "date and slot required")

    def change(shp):
        shp["reattempt"] = {"date": body["date"], "slot": body["slot"]}
        shp["status"] = "REATTEMPT_SCHEDULED"
    return _apply(request, awb, "reattempt", body, change)


@app.post("/v1/shipments/{awb}/address")
async def address(awb: str, request: Request):
    body = await request.json()

    def change(shp):
        shp["address"] = {**shp.get("address", {}), "line1": body["address_line"], "address_line": body["address_line"],
                          "pincode": body["pincode"], "landmark": body.get("landmark")}
    return _apply(request, awb, "address_update", body, change)


@app.post("/v1/shipments/{awb}/rto")
async def rto(awb: str, request: Request):
    body = await request.json()

    def change(shp):
        shp["status"] = "RTO_INITIATED"
    return _apply(request, awb, "rto", body, change)


@app.post("/v1/shipments/{awb}/payment-mode")
async def payment_mode(awb: str, request: Request):
    body = await request.json()

    def change(shp):
        shp["payment_mode"] = "PREPAID"
    return _apply(request, awb, "prepaid_switch", body, change)


UNSERVICEABLE = {"682555", "682559"}  # Lakshadweep


@app.get("/v1/serviceability/{pincode}")
def serviceability(pincode: str, request: Request):
    _gate(request)
    return {"pincode": pincode, "serviceable": pincode not in UNSERVICEABLE}


@app.get("/_ledger")
def ledger(x_api_key: str = Header(...)):
    return tenants[x_api_key].ledger
