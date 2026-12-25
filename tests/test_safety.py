"""M6: no promises, no personal data in prompts, logs or the timeline."""
import logging
import string

import pytest

from app import db
from app.agent import safety
from app.agent.pii import LogFormatter, Vault, mask_phone
from app.agent.templates import T
from app.models import TimelineEvent
from tests.helpers import chat


def test_no_text_makes_a_promise():
    assert [(lang, key) for lang in T for key, text in T[lang].items() if safety.violates(text)] == []


@pytest.mark.parametrize("bad", [
    "You will get a full refund tomorrow", "We'll give you 20% off on your next order", "Your cashback has been credited",
    "refund mil jayega", "आपको रिफंड मिलेगा", "உங்களுக்கு ரீஃபண்ட் கிடைக்கும்"])
def test_promises_are_caught(bad):
    assert safety.violates(bad)


def test_all_languages_have_the_same_texts_with_the_same_blanks():
    blanks = lambda text: {name for _, name, _, _ in string.Formatter().parse(text) if name}
    for lang in ("hinglish", "hi", "ta"):
        assert set(T[lang]) == set(T["en"])
        assert [k for k in T["en"] if blanks(T[lang][k]) != blanks(T["en"][k])] == []


def test_vault_hides_everything_personal():
    masked = Vault(known_names=["Rahul Sharma"], codes=["DLV100000", "ORD-5000"]).mask(
        "rahul here, flat 402, pin 560034, call 9876543210 or rahul@x.com about dlv100000 / ORD-5000, come at 5")
    for secret in ("rahul", "402", "560034", "9876543210", "dlv100000", "5000"):
        assert secret not in masked.lower()
    assert "come at 5" in masked  # the model still needs the time


def test_logs_are_masked_even_in_stack_traces():
    try:
        raise ValueError("customer 9876543210 at rahul@x.com")
    except ValueError as e:
        record = logging.LogRecord("x", logging.ERROR, "f", 1, "GET /c/abc123.def456?x=1 for %s", ("9876543210",), (type(e), e, e.__traceback__))
    line = LogFormatter().format(record)
    assert "9876543210" not in line and "rahul@x.com" not in line and "abc123" not in line
    assert mask_phone("9876543210") == "98xxxxxx10"


def test_timeline_has_no_message_text_and_no_address(app_client, tms_key):
    chat(app_client, "DLV100005", tms_key, "Flat 77, Lotus Street, Anna Nagar 600040 near Ganesh temple, my number is 9876543210", "yes")
    with db.SessionLocal() as s:
        everything = " ".join(str(e.data) for e in s.query(TimelineEvent))
    for secret in ("Lotus", "Flat 77", "Ganesh", "9876543210", "Priya", "600040"):
        assert secret not in everything
