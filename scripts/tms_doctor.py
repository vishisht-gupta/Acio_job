"""Does our TMS adapter fit the real sandbox? Run this once you can reach it.

    python scripts/tms_doctor.py            only reads
    python scripts/tms_doctor.py --write    also tries every write on four sandbox parcels

It uses TMS_API_KEY if it is set, otherwise it creates a new sandbox key. First it reads the TMS docs,
compares every path in them with the ones in app/tms/adapter.py and goes on with the paths from the docs.
Everything printed here, and the text of the docs, is saved to tms_report.txt (values that look personal
are hidden). Every FAIL points to something to correct in app/tms/adapter.py.
"""
import argparse
import html
import re
import sys
from collections import Counter
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx

from app.agent.orchestrator import categorize
from app.config import settings
from app.db import today_ist
from app.tms import adapter
from app.tms.client import TMSClient, TMSError

PERSONAL = re.compile(r"name|phone|mobile|email|address|line|landmark|consignee", re.I)
report: list[str] = []


def out(text: str = ""):
    print(text)
    report.append(text)


def verdict(ok: bool | None, text: str):
    out(f"  {'PASS' if ok else 'WARN' if ok is None else 'FAIL'}  {text}")


def shape(value, key: str = "", depth: int = 0) -> str:
    """The structure of a JSON answer, without personal values."""
    pad = "    " + "  " * depth
    if isinstance(value, dict):
        return "{\n" + "".join(f"{pad}  {k}: {shape(v, k, depth + 1)}\n" for k, v in list(value.items())[:40]) + pad + "}"
    if isinstance(value, list):
        return f"[{len(value)} x {shape(value[0], key, depth)}]" if value else "[]"
    if isinstance(value, str) and PERSONAL.search(key):
        return "<text>"
    return repr(value)[:60]


def answer(r: httpx.Response) -> str:
    try:
        return shape(r.json())
    except ValueError:
        return r.text[:200]


# constant in adapter.py -> (the method we use, words that give the path away in the docs)
PATHS = {
    "NDR_EVENTS_PATH": ("GET", r"ndr|event"),
    "SHIPMENT_PATH": ("GET", r"shipment|awb|track"),
    "SERVICEABILITY_PATH": ("GET", r"serviceab|pin_?code"),
    "REATTEMPT_PATH": ("POST", r"re-?attempt|re-?schedul"),
    "ADDRESS_PATH": ("POST", r"address"),
    "RTO_PATH": ("POST", r"rto|return"),
    "PAYMENT_MODE_PATH": ("POST", r"payment|prepaid|cod"),
}
WITHOUT = {  # we can live without these two
    "SERVICEABILITY_PATH": "we use data/unserviceable_pincodes.txt instead",
    "PAYMENT_MODE_PATH": "take prepaid_switch out of allowed_actions in app/brands.py and data/brands.json, or let ops switch the payment by hand",
}


def read_docs(http: httpx.Client) -> str:
    """The docs as plain text, whatever page or OpenAPI file they are on."""
    texts = []
    for path in ("/", "/docs", "/openapi.json"):
        for _ in range(4):  # the sandbox answers with random 500s
            try:
                r = http.get(path)
            except httpx.HTTPError as e:
                verdict(False, f"GET {path}: {type(e).__name__}")
                break
            if r.status_code < 500:
                break
        else:
            continue
        verdict(True if r.status_code == 200 else None, f"GET {path} -> {r.status_code}")
        if r.status_code != 200:
            continue
        page = r.text
        if "html" in r.headers.get("content-type", ""):
            page = html.unescape(re.sub(r"(?is)<(script|style).*?</\1>|<[^>]+>", " ", page))
        elif "json" in r.headers.get("content-type", "") and "paths" in r.json():  # OpenAPI
            page = "\n".join(f"{method.upper()} {p}" for p, methods in r.json()["paths"].items() for method in methods) + "\n" + page
        texts.append(f"----- {path}\n" + re.sub(r"[ \t]*\n\s*", "\n", page))
    return "\n".join(texts)


def compare_paths(docs: str):
    """Print the paths in the docs next to ours. Where ours isn't in the docs, go on with the best match."""
    found = {(m.upper(), path) for m, path in re.findall(r"\b(GET|POST|PUT|PATCH|DELETE)\b\W{0,12}(/v?[\w/{}<>:.-]+)", docs)}
    found = {(m, re.sub(r"<(\w+)>|:(\w+)", lambda x: "{" + (x[1] or x[2]) + "}", path.rstrip("/.:"))) for m, path in found}
    if not found:
        return verdict(None, "no paths found in the docs. Read them yourself, they are at the end of tms_report.txt")
    out("  In the docs:")
    for method, path in sorted(found, key=lambda x: x[1]):
        out(f"      {method:<6} {path}")
    plain = lambda path: re.sub(r"\{\w+\}", "{}", path)
    for name, (method, words) in PATHS.items():
        ours = getattr(adapter, name)
        if (method, plain(ours)) in {(m, plain(path)) for m, path in found}:
            verdict(True, f"{name} = {ours}")
            continue
        likely = sorted((m != method, plain(path).count("{}") != plain(ours).count("{}"), len(path), m, path) for m, path in found
                        if re.search(words, path, re.I) and (m == "GET") == (method == "GET"))
        if not likely:
            advice = WITHOUT.get(name)
            verdict(None if advice else False, f"{name} = {ours} is not in the docs, and nothing looks like it" + (f": {advice}" if advice else ""))
            continue
        *_, docs_method, theirs = likely[0]
        theirs = re.sub(r"\{\w+\}", re.search(r"\{\w+\}", ours)[0] if "{" in ours else "", theirs)
        other_method = "" if docs_method == method else f" and use {docs_method} in build_write()"
        verdict(False, f'{name} = {ours} is not in the docs. Set it to "{theirs}"{other_method}')
        setattr(adapter, name, theirs)  # only for the rest of this run


def get_key(http: httpx.Client) -> str:
    if settings.tms_api_key:
        verdict(True, "using TMS_API_KEY")
        return settings.tms_api_key
    r = http.post("/v1/sandbox/tenants", json={})
    key = adapter.pick(r.json(), "api_key", "apiKey", "key", "token", "tms_api_key") if r.status_code < 300 else None
    verdict(bool(key), f"POST /v1/sandbox/tenants -> {r.status_code}, fields: {list(r.json()) if r.status_code < 300 else r.text[:200]}")
    if not key:
        raise SystemExit("No key. Look at the answer above.")
    print(f"\n  Your sandbox key (put it in .env as TMS_API_KEY, never in git): {key}\n")
    return key


def check_reads(client: TMSClient) -> dict[str, list[str]]:
    out("\n2. NDR events")
    data = client.get(adapter.NDR_EVENTS_PATH, {"limit": 100})
    items, _, _ = adapter.parse_page(data, 1)
    few, cursor, more = adapter.parse_page(client.get(adapter.NDR_EVENTS_PATH, {"limit": 5}), 1)
    out("  answer: " + shape(data if isinstance(data, list) else {**data, **{k: v[:1] for k, v in data.items() if isinstance(v, list)}}))
    verdict(bool(items), f"{len(items)} events on the first page")
    verdict(True if len(few) == 5 else None, f"?limit=5 gives {len(few)} events")
    verdict(bool(cursor or more), f"we know how to get the next page (cursor {cursor!r}, more pages {more})")
    events = [adapter.normalize_event(e) for e in items]
    verdict(all(e["awb"] for e in events), "every event has an AWB")
    verdict(all(e["reason_code"] or e["reason_text"] for e in events), "every event has a reason")
    by_reason, codes = {}, Counter()
    for e in events:
        category = categorize(e["reason_code"], e["reason_text"])
        codes[(e["reason_code"], category)] += 1
        by_reason.setdefault(category, []).append(e["awb"])
    for (code, category), n in codes.most_common(15):
        verdict(None if category == "OTHER" else True, f"{n:>3} x reason {code!r} -> playbook {category}")

    out("\n3. One shipment")
    awb = events[0]["awb"]
    shipment = adapter.get_shipment(client, awb)
    out("  answer: " + shape(shipment["raw"]))
    for name in ("awb", "customer_name", "phone", "pincode", "cod_amount", "payment_mode", "brand_id", "order_ref", "language", "state"):
        found = shipment[name] not in (None, "", "default")
        verdict(found if name in ("awb", "phone", "pincode") else found or None, f"{name}: {'found' if found else 'NOT FOUND'}")

    out("\n4. Finding the event of one AWB")
    only = adapter.parse_page(client.get(adapter.NDR_EVENTS_PATH, {"awb": awb, "limit": 100}), 1)[0]
    filtered = bool(only) and all(adapter.normalize_event(e)["awb"] == awb for e in only)
    verdict(filtered or None, "?awb= works" if filtered else "?awb= is ignored: we would read the whole list once per key")
    verdict(True if adapter.check_serviceable(client, shipment["pincode"] or "110001") is not None else None, "the TMS can tell us which pincodes it serves")
    return by_reason


def check_writes(client: TMSClient, by_reason: dict[str, list[str]]):
    out("\n5. Writes (on sandbox parcels)")
    awbs = [a for group in by_reason.values() for a in group]
    day = (today_ist() + timedelta(days=1)).isoformat()
    tries = [("reattempt", {"date": day, "window": "evening", "note": "Please call before coming."}), ("prepaid_switch", {"payment_mode": "PREPAID"}),
             ("address_update", {"address_line": "Flat 1, Test Street", "pincode": None, "landmark": "Clock Tower"}), ("rto", {"reason": "customer_declined"})]
    for (action, payload), awb in zip(tries, dict.fromkeys(awbs)):
        before = adapter.get_shipment(client, awb)
        payload = {k: before["pincode"] if v is None else v for k, v in payload.items()}
        method, path, body = adapter.build_write(action, awb, payload)
        r = client._send(method, path, body=body, idem=f"doctor-{awb}-{action}")
        out(f"  {method} {path} {body} -> {r.status_code}: {answer(r)}")
        if r.status_code >= 400:
            random_error = r.status_code >= 500
            verdict(None if random_error else False, f"{action}: " + ("random 500? run it again" if random_error else "refused. Compare path and body with the docs"))
            continue
        result = adapter.compare(action, payload, adapter.fingerprint(before["raw"]), adapter.get_shipment(client, awb)["raw"])
        found = result == adapter.APPLIED
        verdict(found, f"{action}: after the write, the shipment looks '{result}'" + ("" if found else " -> we could not find a lost write again"))
        again = client._send(method, path, body=body, idem=f"doctor-{awb}-{action}")
        out(f"  same Idempotency-Key again -> {again.status_code}: {'the same answer' if again.text == r.text else answer(again)}")


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true", help="also test the writes")
    args = ap.parse_args()
    out(f"TMS doctor for {settings.tms_base_url}\n\n1. Docs and key")
    docs = ""
    try:
        with httpx.Client(base_url=settings.tms_base_url, timeout=20, follow_redirects=True) as http:
            docs = read_docs(http)
            compare_paths(docs)
            client = TMSClient(get_key(http))
        by_reason = check_reads(client)
        if args.write:
            check_writes(client, by_reason)
    except (TMSError, httpx.HTTPError) as e:
        verdict(False, f"stopped: {e} {getattr(e, 'body', '') or ''}")
    fails = sum("  FAIL  " in line for line in report)
    out(f"\n{fails} FAIL. " + ("Correct app/tms/adapter.py and run this again." if fails else "The adapter fits."))
    Path("tms_report.txt").write_text("\n".join(report) + "\n\n\nTHE DOCS\n" + docs[:60_000], encoding="utf-8")
    print("Saved to tms_report.txt")


if __name__ == "__main__":
    main()
