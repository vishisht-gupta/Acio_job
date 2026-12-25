"""Dress rehearsal: play customers through the test hooks, then check the TMS, as the organisers will.

    python -m eval.rehearsal
        starts a hostile mock TMS (30 calls/min, random 500s, lost answers) and the app, and plays 27 customers.
    python -m eval.rehearsal --url https://my-app.onrender.com --tms-key KEY
        the same customers against your live link and the real sandbox. It picks parcels by failure reason.

The customers read the agent's messages with a few patterns of their own and don't look inside the app.
For each one we check: did the right change land in the TMS (exactly once, on the mock), did the agent
answer in the customer's language, and did it ever promise a refund?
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
from app.db import today_ist
from app.tms import adapter
from app.tms.client import TMSClient

# what is the agent asking? (English | Hinglish | Hindi | Tamil)
ASKS = [
    ("confirm", re.compile(r"YES to (?:confirm|cancel)|(?:Confirm|Cancel) ke liye YES|(?:पुष्टि|रद्द करने) के लिए हाँ|உறுதிப்படுத்த ஆம்|ரத்து செய்ய ஆம்")),
    ("online?", re.compile(r"pay online \(|online \(UPI|ऑनलाइन \(UPI|ஆன்லைனில் \(UPI")),
    ("time", re.compile(r"What time|kaunsa time|कौन सा समय|எந்த நேரம்")),
    ("day", re.compile(r"Which day|kaunsa din|कौन सा दिन|எந்த நாள்")),
    ("pincode", re.compile(r"the 6-digit pincode for|valid 6-digit pincode|pincode kya hai|sahi 6-digit pincode|पिनकोड क्या है|6 अंकों का पिनकोड भेजें|பின்கோடு என்ன|பின்கோடை அனுப்புங்கள்")),
    ("address", re.compile(r"send your full address|poora address bhejein|पूरा पता भेजें|முழு முகவரியை")),
]
YES = {"en": "yes", "hinglish": "haan", "hi": "हाँ", "ta": "ஆம்"}
SCRIPT = {"hi": re.compile("[\u0900-\u097f]"), "ta": re.compile("[\u0b80-\u0bff]")}


@dataclass
class Customer:
    name: str
    reason: str                 # which failure reason their parcel must have
    lang: str
    first: str                  # their first message
    expect: list                # [(action, {"day": n, "window": w} or {"pincode": p, "address_line": a})]
    answers: dict = field(default_factory=dict)  # question -> answer; a list is used up one by one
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
    Customer("stop", "UNREACHABLE", "en", "STOP", [], silent_after=True),
    Customer("rude", "UNREACHABLE", "hinglish", "tum log chutiya ho", [], silent_after=True),
    Customer("full address at once", "ADDRESS", "en", "Flat 12, Green Residency, 2nd Main Road, near City Mall, pincode {pin}",
             [("address_update", {"pincode": "{pin}", "address_line": "Flat 12, Green Residency, 2nd Main Road"}), SLOT(1)]),
    Customer("address in pieces", "ADDRESS", "hinglish", "H.No 45, Gandhi Nagar, gali 3",
             [("address_update", {"pincode": "{pin}", "address_line": "H.No 45, Gandhi Nagar, gali 3"}), SLOT(2, "evening")],
             {"pincode": ["1234", "{pin}"], "confirm": ["parso shaam ko bhejna", "haan"]}),
    Customer("tamil address", "ADDRESS", "ta", "எண் 5, பாரதி தெரு, {pin}, விநாயகர் கோயில் அருகில்",
             [("address_update", {"pincode": "{pin}", "address_line": "எண் 5, பாரதி தெரு"}), SLOT(1)]),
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
        if asked is None:
            break
        queue = answers.get(asked) or ([YES[c.lang]] if asked == "confirm" else [fill(c.first)])
        message = fill(queue.pop(0) if len(queue) > 1 else queue[0])
    if c.silent_after and post(f"/api/eval/conversations/{opened['conversation_id']}/messages", {"text": "hello?"})[1]:
        result["problems"].append("the agent wrote again")
    if c.lang in SCRIPT and not SCRIPT[c.lang].search(last):
        result["problems"].append(f"last answer is not in {c.lang}: {last[:60]!r}")
    result["expect"] = [(action, {k: fill(v) if isinstance(v, str) else v for k, v in want.items()}) for action, want in c.expect]
    return result


# --------------------------------------------------------------------------- did it land in the TMS?
def check(r: dict, raw: dict, ledger: list | None) -> None:
    for action, want in r["expect"]:
        want = dict(want)
        if "day" in want:
            want["date"] = (today_ist() + timedelta(days=want.pop("day"))).isoformat()
        windows = [want.pop("window")] if want.get("window") else ["morning", "afternoon", "evening"]
        if not any(adapter.is_applied(action, {**want, "window": w}, raw) for w in windows):
            r["problems"].append(f"the TMS does not show {action} {want} {windows if len(windows) == 1 else ''}")
    if ledger is not None:  # only the mock can tell us how often something was written
        done = [e["action"] for e in ledger if e["awb"] == r["awb"]]
        if done != [a for a, _ in r["expect"]]:
            r["problems"].append(f"writes in the TMS: {done}")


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


def run(url: str, tms_url: str, key: str, workers: int, ledger_url: str | None) -> list[dict]:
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
                pin = adapter.get_shipment(client, awb)["pincode"] or "600040"
                pin = pin[:-1] + ("1" if pin[-1] != "1" else "2")  # a neighbouring pincode, so the address really changes
            with httpx.Client(base_url=url, timeout=120) as http:
                return play(c, http, key, awb, pin)
        except Exception as e:
            return {"customer": c.name, "awb": awb, "log": [], "slowest": 0, "problems": [f"crashed: {e!r}"], "expect": []}
    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(one, jobs))
    client.limiter.limit = 25  # the customers are done: now we may use the key ourselves
    ledger = httpx.get(ledger_url, headers={"X-API-Key": key}).json() if ledger_url else None
    for r in results:
        if r["expect"]:
            check(r, adapter.get_shipment(client, r["awb"])["raw"], ledger)
    return results


# --------------------------------------------------------------------------- start everything locally
def wait_for(url: str) -> None:
    for _ in range(100):
        try:
            if httpx.get(url, timeout=1).status_code < 500:
                return
        except httpx.HTTPError:
            time.sleep(0.2)
    raise SystemExit(f"{url} did not start")


def local_servers(error_rate: float, lost_rate: float):
    env = {**os.environ, "MOCK_ERROR_RATE": str(error_rate), "MOCK_LOST_RESPONSE_RATE": str(lost_rate), "MOCK_RPM": "30",
           "TMS_BASE_URL": "http://127.0.0.1:9100", "EVAL_HOOKS_ENABLED": "true",
           "DATABASE_URL": os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tempfile.mktemp(suffix='.db')}"}
    procs = [subprocess.Popen([sys.executable, "-m", "uvicorn", app, "--port", port, "--log-level", "warning"], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
             for app, port in (("mock_tms.app:app", "9100"), ("app.main:app", "8100"))]
    wait_for("http://127.0.0.1:9100/docs")
    wait_for("http://127.0.0.1:8100/healthz")
    return procs


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", help="your live link (default: start the app here)")
    ap.add_argument("--tms-url", default=os.getenv("TMS_BASE_URL", "https://d1koyi9gmfyw6w.cloudfront.net"))
    ap.add_argument("--tms-key")
    ap.add_argument("--workers", type=int, default=4, help="customers at the same time")
    ap.add_argument("--error-rate", type=float, default=0.15)
    ap.add_argument("--lost-rate", type=float, default=0.3)
    ap.add_argument("--show", action="store_true", help="print every conversation, not only the failed ones")
    args = ap.parse_args()

    procs = []
    if args.url:
        if not args.tms_key:
            raise SystemExit("--url also needs --tms-key (a sandbox key; the customers' parcels are taken from it)")
        target = (args.url.rstrip("/"), args.tms_url, args.tms_key, args.workers, None)
    else:
        procs = local_servers(args.error_rate, args.lost_rate)
        target = ("http://127.0.0.1:8100", "http://127.0.0.1:9100", f"sk_rehearsal_{int(time.time())}", args.workers, "http://127.0.0.1:9100/_ledger")
    started = time.monotonic()
    try:
        results = run(*target)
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
