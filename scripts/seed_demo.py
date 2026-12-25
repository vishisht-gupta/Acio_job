"""Fill the live console with a realistic mix: scripted customers answer the chats that are waiting.

    python scripts/seed_demo.py https://your-app.onrender.com

The chats themselves come from the TMS (POLL_ENABLED=true, or start some with "Start chat"). This script
logs in to the console, opens the waiting chats and answers through the normal customer chat link, so
every rescue you see went the whole way: TMS event -> chat -> customer -> TMS write.
"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx

SCRIPTS = {  # what this kind of customer writes. An empty list = never answers.
    "UNREACHABLE": [["kal shaam 6 baje ke baad", "haan"], [], ["Nobody came to my house!", "tomorrow", "between 2 and 4", "yes"],
                    ["நாளை மாலை வாங்க", "ஆம்"], ["Will I get a discount?", "ok, day after tomorrow in the morning then", "yes"]],
    "ADDRESS": [["எண் 12, பாரதி தெரு, {pin}, விநாயகர் கோயில் அருகில்", "ஆம்", "ஆம்"], ["Flat 12, Green Residency, 2nd Main Road, near City Mall, pincode {pin}", "yes"],
                ["address is correct, please call me before coming", "tomorrow evening", "yes"], []],
    "NOT_ORDERED": [["मैंने यह ऑर्डर नहीं किया", "हाँ"], ["haan wife ne order kiya tha, kal shaam bhej do", "haan"]],
    "REFUSED": [["I was in a meeting", "tomorrow morning", "yes"], ["எனக்கு இந்த ஆர்டர் வேண்டாம்", "ஆம்"], ["I want to talk to a real person"]],
    "NO_CASH": [["ऑनलाइन कर दूंगा, लिंक भेजिए", "हाँ", "हाँ"], ["mujhe kisi insaan se baat karni hai"], ["I will keep the cash ready, come tomorrow evening", "yes"]],
    "LATER": [["day after tomorrow in the evening", "yes"], ["STOP"], ["parso subah", "haan"]],
    "OTHER": [["tomorrow evening please", "yes"], []],
}


def fill(url: str, expect: int = 0):
    """Answer every chat that waits for a customer. After a fresh start they need a few seconds to come in from
    the TMS: `expect` says how many to wait for."""
    http = httpx.Client(base_url=url.rstrip("/"), timeout=120)
    http.post("/api/ops/login", json={"username": os.getenv("OPS_USERNAME", "ops@dellivery.test"),
                                      "password": os.getenv("OPS_PASSWORD", "rescue-demo-2026")}).raise_for_status()
    for _ in range(60):
        waiting = [c for c in http.get("/api/ops/conversations?state=AWAITING_REPLY").json() if c["channel"] == "webchat"]
        if len(waiting) >= expect:
            break
        time.sleep(1)
    print(f"{len(waiting)} chats are waiting for a customer")
    used: dict[str, int] = {}
    for c in waiting:
        reason = c["reason"]
        script = SCRIPTS[reason][used.get(reason, 0) % len(SCRIPTS[reason])]
        used[reason] = used.get(reason, 0) + 1
        detail = http.get(f"/api/ops/conversations/{c['id']}").json()
        token = detail["chat_link"].rsplit("/c/", 1)[1]
        for text in script:
            http.post(f"/api/chat/{token}/messages", json={"text": text.replace("{pin}", detail["pincode"] or "600040")}).raise_for_status()
        print(f"  {c['awb']}  {reason:<12} {len(script)} messages -> {http.get(f'/api/chat/{token}').json()['state']}")


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    fill(sys.argv[1])


if __name__ == "__main__":
    main()
