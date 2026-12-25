"""Does our TMS adapter still fit the real sandbox? Call by call, without the app.

    python scripts/tms_doctor.py            only reads
    python scripts/tms_doctor.py --write    also every write, on fresh test parcels that it creates for this

It uses TMS_API_KEY if it is set. Otherwise it creates a new sandbox key and prints it: put that one in .env and in the
settings of your host. Everything else that is printed, and the text of the docs, is saved to tms_report.txt.
Every FAIL points to something to correct in app/tms/adapter.py.
"""
import argparse
import re
import secrets
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx

from app.agent import days
from app.agent.orchestrator import categorize
from app.config import settings
from app.tms import adapter
from app.tms.client import AmbiguousWrite, TMSClient, TMSError

report: list[str] = []


def out(text: str = ""):
    print(text)
    report.append(text)


def verdict(ok: bool | None, text: str):
    out(f"  {'PASS' if ok else 'WARN' if ok is None else 'FAIL'}  {text}")


def why(e: Exception) -> str:
    """ "ConnectError" alone helps nobody: say what is wrong and what to try."""
    text = str(e) or type(e).__name__
    if re.search(r"getaddrinfo|name or service|nodename|name resolution", text, re.I):
        return f"{settings.tms_base_url} does not exist in DNS. Is TMS_BASE_URL the address from the current brief? If your browser can't open it either, ask the organisers. ({text})"
    if re.search("certificate", text, re.I):
        return f"the certificate is not trusted. Often the antivirus of the computer puts its own one in between. Try another computer or network. ({text})"
    if isinstance(e, httpx.TransportError):
        return f"no connection to {settings.tms_base_url}. A firewall may block it: try your phone's hotspot. ({text})"
    return text


def check_docs(http: httpx.Client) -> str:
    docs = http.get("/").text
    ours = [("GET", adapter.NDR_PATH), ("GET", adapter.SHIPMENT_PATH), ("GET", adapter.PINCODE_PATH), ("POST", adapter.WEBHOOKS_PATH),
            *[("POST", path) for path in adapter.WRITE_PATHS.values()]]
    for method, path in ours:
        verdict(bool(re.search(rf"\b{method}\s+{re.escape(path)}(?![\w/{{])", docs)), f"{method} {path} is in the docs")
    return docs


def get_key(http: httpx.Client) -> str:
    if settings.tms_api_key:
        verdict(True, "using TMS_API_KEY")
        return settings.tms_api_key
    r = http.post("/v1/sandbox/tenants", json={"name": "ndr-rescue"})
    if r.status_code != 201:
        raise TMSError(f"we got no key: {r.status_code} {r.text[:200]}")
    verdict(True, "created a new sandbox key")
    print(f"\n  TMS_API_KEY={r.json()['api_key']}\n\n  Put this line in .env, and the key in the settings of your host. Never in git.\n")
    return r.json()["api_key"]


def check_reads(client: TMSClient):
    out("\n2. Failed deliveries")
    first = client.get(adapter.NDR_PATH, {"status": "open", "page": 1, "per_page": adapter.PER_PAGE})
    events = [adapter.normalize_event(e) for e in first["data"]]
    verdict(bool(events), f"{first['total']} open events, {len(events)} on the first page")
    verdict(first["next_page"] == (2 if first["total"] > adapter.PER_PAGE else None), f"next_page is {first['next_page']}")
    playbooks = Counter((e["reason_code"], e["reason_text"], categorize(e["reason_code"], e["reason_text"])) for e in events)
    for (code, remark, category), n in playbooks.most_common():
        verdict(category != "OTHER" or None, f"{n:>3} x {code}, {remark!r} -> playbook {category}")

    out("\n3. One shipment")
    shipment, event = adapter.get_ndr_for_awb(client, events[0]["awb"])
    verdict(event["event_id"] == events[0]["event_id"], "?awb= finds its event")
    for name in ("customer_name", "phone", "pincode", "city", "address", "item", "cod_amount", "payment_mode", "brand_name"):
        verdict(bool(shipment[name]), name)  # only whether it is there: the report may be passed on
    verdict({"status", "next_attempt", "opted_out"} <= set(shipment["raw"]), "status, next_attempt, opted_out")
    verdict(adapter.check_serviceable(client, "560034") is True and adapter.check_serviceable(client, "999999") is False, "the TMS knows which pincodes it serves")


def check_writes(client: TMSClient):
    day = days.next_day().isoformat()
    tries = [("reattempt", {"date": day, "window": "evening", "note": "Please call before coming."}),
             ("address_update", {"address_line": "Flat 1, Test Street", "landmark": "Clock Tower", "pincode": "560034"}),
             ("prepaid_switch", {}), ("rto", {"reason": "Customer does not want it"}), ("opt_out", {})]
    out("\n4. Writes, each on its own test parcel")
    for action, payload in tries:
        awb = client.write("/v1/sandbox/ndr", {"reason_code": "CUSTOMER_NOT_REACHABLE", "language": "en", "customer_name": "Test Parcel"}, secrets.token_hex(8))["awb"]
        for attempt in (1, 2):  # the second time with the same key: nothing may happen
            try:
                adapter.write_action(client, action, awb, payload, f"doctor-{awb}")
            except AmbiguousWrite as e:
                verdict(None, f"{action}: no clear answer ({e}). We look at the shipment instead")
        raw = adapter.get_shipment(client, awb)
        verdict(adapter.is_applied(action, payload, raw), f"{action}: the shipment shows it")
        verdict(len(raw["timeline"]) == 2, f"{action}: once, although we sent it twice with one Idempotency-Key")
    verdict(refusal(client, awb, tries[0][1]) == "OPTED_OUT", "after an opt-out the TMS refuses a new attempt")
    awb = client.write("/v1/sandbox/ndr", {"reason_code": "CUSTOMER_NOT_REACHABLE"}, secrets.token_hex(8))["awb"]
    verdict(refusal(client, awb, {**tries[0][1], "date": "2020-01-01"}) == "BAD_DATE", "it refuses a day in the past")


def refusal(client: TMSClient, awb: str, payload: dict) -> str:
    try:
        adapter.write_action(client, "reattempt", awb, payload, secrets.token_hex(8))
    except TMSError as e:
        return getattr(e, "code", "")
    return "accepted"


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true", help="also test the writes")
    args = ap.parse_args()
    out(f"TMS doctor for {settings.tms_base_url}\n\n1. Docs and key")
    docs, finished = "", False
    try:
        with httpx.Client(base_url=settings.tms_base_url, timeout=20, follow_redirects=True) as http:
            docs = check_docs(http)
            client = TMSClient(get_key(http))
        check_reads(client)
        if args.write:
            check_writes(client)
        finished = True
    except (TMSError, httpx.HTTPError) as e:
        verdict(False, f"stopped: {why(e)}")
    fails = sum("  FAIL  " in line for line in report)
    if not finished:
        out('\nThe check could not finish. Solve what it says after "stopped" and run this again.')
    else:
        out(f"\n{fails} FAIL. " + ("Correct app/tms/adapter.py and run this again." if fails else "The adapter fits."))
    Path("tms_report.txt").write_text("\n".join(report) + "\n\n\nTHE DOCS\n" + docs[:60_000], encoding="utf-8")
    print("Saved to tms_report.txt")


if __name__ == "__main__":
    main()
