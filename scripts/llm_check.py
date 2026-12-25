"""Try the configured LLM on messages the rules can't read. Needs LLM_BASE_URL, LLM_API_KEY and LLM_MODEL.

    python scripts/llm_check.py
"""
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agent import nlu
from app.db import today_ist

today = today_ist()
DAY = lambda n: (today + timedelta(days=n)).isoformat()
CASES = [  # (message, what we asked, what we expect)
    ("I'm back from my trip the day after tomorrow, any moment after that works", "date", {"date": DAY(2)}),
    ("once I am back from office, tomorrow", "date", {"date": DAY(1), "window": "evening"}),
    ("office se aane ke baad hi mil paunga kal", "date", {"date": DAY(1), "window": "evening"}),
    ("mujhe ab iski koi zaroorat mehsoos nahi hoti", "refusal_reason", {"intent": "refuse"}),
    ("यह तो मैंने मंगवाया ही नहीं था कभी", "not_ordered_check", {"intent": "not_ordered"}),
    ("अब इसका कोई फायदा नहीं, रहने दीजिए", "refusal_reason", {"intent": "refuse"}),
    ("நான் வேலை முடிஞ்சு வந்த பிறகு நாளைக்கு குடுங்க", "date", {"date": DAY(1), "window": "evening"}),
    ("எனக்கு இப்போ இது தேவைப்படல", "refusal_reason", {"intent": "refuse"}),
    ("wallet was empty when he came", "refusal_reason", {"intent": "no_cash"}),
    ("the box is lying on my table since morning", "date", {"intent": "received"}),
    ("hum log ab wahan rehte hi nahi", "date", {"intent": "wrong_address"}),
    ("in the middle of a wedding, can't type", "date", {"intent": "later"}),
    ("does it come with a charger?", "date", {"intent": "question"}),
    ("what is the weather in Delhi", "date", {"intent": "other"}),
]


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles
    if not nlu.models():
        raise SystemExit("Set LLM_BASE_URL, LLM_API_KEY and LLM_MODEL first.")
    good = 0
    for text, awaiting, expected in CASES:
        answer, calls = nlu.ask(text, today, "UNREACHABLE", awaiting)
        ok = answer is not None and all(answer.get(k) == v for k, v in expected.items())
        good += ok
        used = calls[-1] if calls else {"model": "(all resting)", "latency_ms": 0}
        print(f"{'ok  ' if ok else 'FAIL'} {used['model']} {used['latency_ms']} ms  {text!r}\n       got {answer}, expected {expected}")
    print(f"\n{good} of {len(CASES)} as expected")


if __name__ == "__main__":
    main()
