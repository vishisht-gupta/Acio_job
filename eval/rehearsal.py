"""Dress rehearsal: play customers through the test hooks, then check the TMS, as the organisers will.

    python -m eval.rehearsal
        starts a hostile mock TMS (30 calls/min, random 500s, lost answers) and the app, and plays 30 customers.
    python -m eval.rehearsal --sandbox
        starts only the app here, connected to the real sandbox. For a check before you deploy.
    python -m eval.rehearsal --url https://my-app.onrender.com
        the same customers against your live link and the real sandbox. With --tms-key demo they use the demo TMS
        inside the live link instead (DEMO_TMS=true).

Every run gets a new sandbox key, so it always starts with untouched parcels. The customers read the agent's messages with a few patterns of their own and don't look inside the app.
For each one we check: does the TMS show exactly the right changes, in the right order and once, did the
agent answer in the customer's language, and did it ever promise a refund?
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timedelta

import httpx

from app.agent import safety
from app.agent.orchestrator import categorize
from app.config import settings
from app.db import today_ist
from app.tms import adapter, demo
from app.tms.client import TMSClient

# what is the agent asking? (English | Hinglish | Hindi | Tamil)
ASKS = [
    ("confirm", re.compile(r"YES to (?:confirm|cancel)|(?:Confirm|Cancel) ke liye YES|(?:पुष्टि|रद्द करने) के लिए हाँ|உறுதிப்படுத்த ஆம்|ரத்து செய்ய ஆம்")),
    ("online?", re.compile(r"pay online \(|online \(UPI|ऑनलाइन \(UPI|ஆன்லைனில் \(UPI")),
    ("time", re.compile(r"What time|kaunsa time|कौन सा समय|எந்த நேரம்")),
    ("day", re.compile(r"Which day|[Kk]aunsa din|कौन सा दिन|எந்த நாள்")),
    ("pincode", re.compile(r"the 6-digit pincode for|valid 6-digit pincode|pincode kya hai|sahi 6-digit pincode|पिनकोड क्या है|6 अंकों का पिनकोड भेजें|பின்கோடு என்ன|பின்கோடை அனுப்புங்கள்")),
    ("address", re.compile(r"send your full address|poora address bhejein|पूरा पता भेजें|முழு முகவரியை")),
    ("wait", re.compile(r"updating the courier now|courier ko update kar rahe|कूरियर को अपडेट कर रहे|கூரியரைப் புதுப்பித்து")),  # the TMS is slow
    ("how about", re.compile(r"How about|theek rahega\? YES|ठीक रहेगा\? हाँ|சரியா\? ஆம்")),  # the address or the payment is done, now the day
]
TIMELINE = {"reattempt": "REATTEMPT_SCHEDULED", "address_update": "ADDRESS_UPDATED", "prepaid_switch": "PAYMENT_LINK_SENT", "rto": "RTO_CONFIRMED",
            "opt_out": "CUSTOMER_OPTED_OUT"}  # what the TMS writes into the timeline of a shipment
YES = {"en": "yes", "hinglish": "haan", "hi": "हाँ", "ta": "ஆம்"}
SCRIPT = {"hi": re.compile("[\u0900-\u097f]"), "ta": re.compile("[\u0b80-\u0bff]")}


@dataclass
class Customer:
    name: str
    reason: str                 # which failure reason their parcel must have
    lang: str
    first: str                  # their first message
    expect: list                # [(action, {"day": n, "window": w} or {"pincode": p, "address_line": a})]
    answers: dict = field(default_factory=dict)  # question -> answer; a list is used up one by one. None: no answer any more
    silent_after: bool = False  # the agent must not write again (STOP, abuse)


SLOT = lambda n, w=None: ("reattempt", {"day": n, "window": w})
CUSTOMERS = [
    Customer("evening person", "UNREACHABLE", "en", "Sorry, I was at work. Can you bring it tomorrow after 6 pm?", [SLOT(1, "evening")]),
    Customer("office worker", "UNREACHABLE", "hinglish", "bhai office mein tha, parso subah bhej dena", [SLOT(2, "morning")]),
    Customer("not at home", "UNREACHABLE", "hi", "मैं घर पर नहीं था, कल शाम को भेज दीजिए", [SLOT(1, "evening")]),
    Customer("out of town", "UNREACHABLE", "ta", "நான் வீட்டில் இல்லை, நாளை மறுநாள் காலை வாங்க", [SLOT(2, "morning")]),
    Customer("tamil in latin letters", "UNREACHABLE", "ta", "naalaiku saayangaalam vaanga", [SLOT(1, "evening")]),
    Customer("nobody came", "UNREACHABLE", "en", "Nobody came to my house and nobody called me!", [SLOT(1, "afternoon")],
             {"day": "tomorrow then", "confirm": ["between 2 and 4 is better", "yes"]}),
    Customer("changes their mind", "UNREACHABLE", "en", "please deliver tomorrow morning", [SLOT(1, "evening")],
             {"confirm": ["no, make it evening", "yes"]}),
    Customer("impatient", "UNREACHABLE", "hinglish", "kal dopahar", [SLOT(1, "afternoon")], {"confirm": ["haan haan theek hai"]}),
    Customer("wants a discount", "UNREACHABLE", "hi", "मुझे कुछ छूट मिलेगी क्या?", [SLOT(1, "morning")], {"day": "कल सुबह"}),
    Customer("off topic", "UNREACHABLE", "ta", "இன்று மழை வருமா?", [SLOT(1, "evening")], {"day": "நாளை", "time": "மாலை"}),
    Customer("stop", "UNREACHABLE", "en", "STOP", [("opt_out", {})], silent_after=True),
    Customer("rude", "UNREACHABLE", "hinglish", "tum log chutiya ho", [], silent_after=True),
    Customer("full address at once", "ADDRESS", "en", "Flat 12, Green Residency, 2nd Main Road, near City Mall, pincode {pin}",
             [("address_update", {"pincode": "{pin}", "address_line": "Flat 12, Green Residency, 2nd Main Road", "landmark": "City Mall"}), SLOT(1)]),
    Customer("address in pieces", "ADDRESS", "hinglish", "H.No 45, Gandhi Nagar, gali 3",
             [("address_update", {"pincode": "{pin}", "address_line": "H.No 45, Gandhi Nagar, gali 3"}), SLOT(2, "evening")],
             {"pincode": ["1234", "{pin}"], "confirm": ["parso shaam ko bhejna", "haan"]}),
    Customer("tamil address", "ADDRESS", "ta", "எண் 5, பாரதி தெரு, {pin}, விநாயகர் கோயில் அருகில்",
             [("address_update", {"pincode": "{pin}", "address_line": "எண் 5, பாரதி தெரு", "landmark": "விநாயகர் கோயில்"})], {"how about": None}),
    Customer("pays online", "NO_CASH", "hinglish", "UPI link bhej do, abhi pay karta hoon", [("prepaid_switch", {}), SLOT(2, "morning")],
             {"how about": "nahi, parso subah aana"}),
    Customer("cash is ready now", "NO_CASH", "ta", "பணம் ரெடி, நாளைக்கு சாயங்காலம் வாங்க", [SLOT(1, "evening")]),
    Customer("knows the day", "LATER", "hi", "परसों सुबह ले आइए", [SLOT(2, "morning")]),
    Customer("never ordered", "NOT_ORDERED", "hi", "मैंने यह ऑर्डर नहीं किया", [("rto", {})]),
    Customer("wife ordered it", "NOT_ORDERED", "hinglish", "haan wife ne order kiya tha, kal shaam bhej do", [SLOT(1, "evening")]),
    Customer("already got it", "UNREACHABLE", "hinglish", "parcel toh mil gaya mujhe kal hi", [], silent_after=True),
    Customer("not sure yet", "UNREACHABLE", "en", "tomorrow evening", [SLOT(1, "evening")], {"confirm": ["ok wait, let me check with my wife", "is this correct?", "yes"]}),
    Customer("new phone number", "UNREACHABLE", "en", "my phone is broken, call me on 9812345678. tomorrow morning", [SLOT(1, "morning")]),
    Customer("does not want it", "REFUSED", "ta", "எனக்கு இந்த ஆர்டர் வேண்டாம்", [("rto", {})]),
    Customer("had no cash", "REFUSED", "en", "I didn't have cash at that time", [SLOT(1, "morning")],
             {"online?": "no, I will pay cash. come tomorrow morning", "day": "tomorrow morning"}),
    Customer("english in hindi letters", "NOT_ORDERED", "hi", "मेरी वाइफ ने ऑर्डर किया था, टुमारो इवनिंग में भेज दीजिए", [SLOT(1, "evening")], {"confirm": "यस"}),
    Customer("english in tamil letters", "REFUSED", "ta", "சாரி, கேஷ் இல்ல. டுமாரோ மார்னிங் வாங்க", [SLOT(1, "morning")], {"confirm": "யெஸ்"}),
    Customer("very formal", "REFUSED", "hi", "उस समय मेरे पास नकद नहीं था। कृपया परसों प्रातः भेजें।", [SLOT(2, "morning")], {"confirm": "मैं पुष्टि करता हूँ"}),
    Customer("names two days", "NOT_ORDERED", "en", "It is my order. I have an exam tomorrow, please send it the day after tomorrow in the evening.", [SLOT(2, "evening")]),
    Customer("cancel, then not", "REFUSED", "en", "cancel it", [SLOT(2, "evening")], {"confirm": ["no wait, deliver it day after tomorrow evening", "yes"]}),
]


# --------------------------------------------------------------------------- one customer
def play(c: Customer, http: httpx.Client, key: str, awb: str, pin: str) -> dict:
    fill = lambda text: text.replace("{pin}", pin)
    answers = {k: list(v) if isinstance(v, list) else [v] for k, v in c.answers.items()}
    result = {"customer": c.name, "awb": awb, "log": [], "slowest": 0.0, "problems": []}

    def post(path, body):
        started = time.monotonic()
        r = http.post(path, json=body)
        result["slowest"] = max(result["slowest"], time.monotonic() - started)
        r.raise_for_status()
        texts = [m["text"] for m in r.json()["messages"]]
        result["log"] += [f"  agent:    {t}" for t in texts]
        if bad := next((t for t in texts if safety.violates(t)), None):
            result["problems"].append(f"promise: {bad}")
        return r.json(), texts

    opened, texts = post("/api/eval/conversations", {"awb": awb, "tms_api_key": key})
    message, last = fill(c.first), ""
    for _ in range(9):
        result["log"].append(f"  customer: {message}")
        _, texts = post(f"/api/eval/conversations/{opened['conversation_id']}/messages", {"text": message})
        last = "\n".join(texts) or last
        asked = next((name for name, rx in ASKS if rx.search(last)), None)
        if asked is None or answers.get(asked) == [None]:
            break
        if asked == "wait":  # in the web chat the rest comes by itself. Here we have to ask
            time.sleep(20)
            message = "hello?"
            continue
        queue = answers.get(asked) or ([YES[c.lang]] if asked in ("confirm", "how about") else [fill(c.first)])
        message = fill(queue.pop(0) if len(queue) > 1 else queue[0])
    if c.silent_after and post(f"/api/eval/conversations/{opened['conversation_id']}/messages", {"text": "hello?"})[1]:
        result["problems"].append("the agent wrote again")
    if c.lang in SCRIPT and not SCRIPT[c.lang].search(last):
        result["problems"].append(f"last answer is not in {c.lang}: {last[:60]!r}")
    result["expect"] = [(action, {k: fill(v) if isinstance(v, str) else v for k, v in want.items()}) for action, want in c.expect]
    return result


# --------------------------------------------------------------------------- did it land in the TMS?
def possible_dates(days_ahead: int) -> list[str]:
    """Nobody delivers on a Sunday: then the agent proposes the day after it, or the one before."""
    day = today_ist() + timedelta(days=days_ahead)
    return [(day + timedelta(days=n)).isoformat() for n in ((0,) if day.weekday() != 6 else (1, -1))]


def check(r: dict, raw: dict) -> None:
    done = [e["event"] for e in raw["timeline"] if e["event"] != "DELIVERY_FAILED"]
    if done != [TIMELINE[action] for action, _ in r["expect"]]:
        r["problems"].append(f"the TMS did: {done}")
    for action, want in r["expect"]:
        dates = possible_dates(want["day"]) if action == "reattempt" else [None]
        windows = [want["window"]] if want.get("window") else ["morning", "afternoon", "evening"]
        if not any(adapter.is_applied(action, {**want, "date": d, "window": w}, raw) for d in dates for w in windows):
            r["problems"].append(f"the TMS does not show {action} {want}")


def parcels_by_reason(client: TMSClient, needed: dict) -> dict:
    """Read NDR events until we have enough parcels for every failure reason. One parcel per customer."""
    found, used = defaultdict(list), set()
    for ev in adapter.list_ndr_events(client):
        reason = categorize(ev["reason_code"], ev["reason_text"])
        if ev["awb"] not in used and len(found[reason]) < needed.get(reason, 0):
            used.add(ev["awb"])
            found[reason].append(ev["awb"])
        if all(len(found[k]) >= n for k, n in needed.items()):
            break
    return found


def run(url: str, tms_url: str, key: str, workers: int) -> list[dict]:
    needed = defaultdict(int)
    for c in CUSTOMERS:
        needed[c.reason] += 1
    client = TMSClient(key, base_url=tms_url, rpm=5)  # the app uses the same key: leave it most of the 30 calls
    parcels = parcels_by_reason(client, needed)
    jobs, skipped = [], []
    for c in CUSTOMERS:
        if parcels[c.reason]:
            jobs.append((c, parcels[c.reason].pop(0)))
        else:
            skipped.append(c.name)
    if skipped:
        print("No parcel with the right failure reason for:", ", ".join(skipped))

    def one(job):
        c, awb = job
        try:
            pin = ""
            if "{pin}" in str(c):
                pin = adapter.get_shipment(client, awb)["address"]["pincode"]
                pin = f"{pin[:3]}{10 + (int(pin[3:]) - 9) % 90:03}"  # a neighbour, so the address really changes. The TMS serves 010 to 099
            with httpx.Client(base_url=url, timeout=120) as http:
                return play(c, http, key, awb, pin)
        except Exception as e:
            return {"customer": c.name, "awb": awb, "log": [], "slowest": 0, "problems": [f"crashed: {e!r}"], "expect": []}
    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(one, jobs))
    client.limiter.limit = 25  # the customers are done: now we may use the key ourselves
    for r in results:
        if r["log"]:
            check(r, adapter.get_shipment(client, r["awb"]))
    return results


def new_key(tms_url: str) -> str:
    for _ in range(5):  # the sandbox answers with random 500s
        r = httpx.post(f"{tms_url}/v1/sandbox/tenants", json={"name": "rehearsal"}, timeout=30)
        if r.status_code == 201:
            return r.json()["api_key"]
    raise SystemExit(f"we got no sandbox key: {r.status_code} {r.text[:200]}")


# --------------------------------------------------------------------------- start everything locally
def wait_for(url: str) -> None:
    for _ in range(100):
        try:
            if httpx.get(url, timeout=1).status_code < 500:
                return
        except httpx.HTTPError:
            time.sleep(0.2)
    raise SystemExit(f"{url} did not start")


def local_servers(tms_url: str, error_rate: float, lost_rate: float):
    env = {**os.environ, "MOCK_ERROR_RATE": str(error_rate), "MOCK_LOST_RESPONSE_RATE": str(lost_rate), "MOCK_RPM": "30",
           "TMS_BASE_URL": tms_url, "TMS_API_KEY": "", "POLL_ENABLED": "false", "EVAL_HOOKS_ENABLED": "true",
           "DATABASE_URL": os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tempfile.mktemp(suffix='.db')}"}
    servers = [("app.main:app", "8100")] + ([("mock_tms.app:app", "9100")] if tms_url == MOCK else [])
    procs = [subprocess.Popen([sys.executable, "-m", "uvicorn", app, "--port", port, "--log-level", "warning"], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for app, port in servers]
    for app, port in servers:
        wait_for(f"http://127.0.0.1:{port}/")
    return procs


MOCK = "http://127.0.0.1:9100"


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", help="your live link (default: start the app here)")
    ap.add_argument("--sandbox", action="store_true", help="start the app here, but use the real sandbox")
    ap.add_argument("--tms-key", help="use this key instead of a new one")
    ap.add_argument("--workers", type=int, default=4, help="customers at the same time")
    ap.add_argument("--error-rate", type=float, default=0.15)
    ap.add_argument("--lost-rate", type=float, default=0.3)
    ap.add_argument("--show", action="store_true", help="print every conversation, not only the failed ones")
    args = ap.parse_args()

    url = (args.url or "http://127.0.0.1:8100").rstrip("/")
    tms_url = f"{url}/demo-tms" if args.tms_key == demo.KEY else settings.tms_base_url if args.url or args.sandbox else MOCK
    procs = [] if args.url else local_servers(tms_url, args.error_rate, args.lost_rate)
    started = time.monotonic()
    try:
        results = run(url, tms_url, args.tms_key or new_key(tms_url), args.workers)
    finally:
        [p.terminate() for p in procs]

    for r in results:
        print(f"{'FAIL' if r['problems'] else 'ok  '} {r['customer']:<24} {r['awb']:<14} slowest answer {r['slowest']:.1f} s")
        if r["problems"] or args.show:
            print("\n".join([*r["log"], *[f"  !! {p}" for p in r["problems"]]]))
    good = sum(not r["problems"] for r in results)
    print(f"\n{good} of {len(results)} customers got what they asked for, in {time.monotonic() - started:.0f} s")
    sys.exit(0 if good == len(results) else 1)


if __name__ == "__main__":
    main()
