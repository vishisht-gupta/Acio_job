"""Outbound safety filter (M6): the agent must never promise refunds, discounts or offers.

Templates are written to be safe, and tests check every one of them against this
filter. The filter is the second line of defence for anything dynamic.
"""
import re

PROMISE_PATTERNS = [
    # English: "you will get a refund", "we'll give you 10% off", "eligible for cashback"
    r"\b(will|we'll|you'll|shall|can|could|get|give|offer|receive|issue|eligible|entitled|process|credit)\b[^.!?\n]{0,40}\b(refund|discount|cashback|cash back|compensation|coupon|voucher|money back|\d+\s?% off|free)\b",
    r"\b(refund|discount|cashback|compensation|coupon|voucher)\b[^.!?\n]{0,30}\b(will be|is being|has been|approved|processed|credited|initiated|guaranteed)\b",
    # Hinglish: "refund mil jayega", "discount denge"
    r"\b(refund|discount|cashback|paisa wapas|paise wapas|chhoot|chhut)\b[^.!?\n]{0,25}\b(milega|mil jayega|mil jaega|denge|de denge|dunga|karenge|ho jayega)\b",
    # Hindi script
    r"(रिफंड|डिस्काउंट|छूट|पैसे वापस|कैशबैक)[^।!?\n]{0,25}(मिलेगा|मिल जाएगा|देंगे|दे देंगे|हो जाएगा)",
    # Tamil script
    r"(ரீஃபண்ட்|தள்ளுபடி|கேஷ்பேக்|பணம் திரும்ப)[^.!?\n]{0,30}(கிடைக்கும்|தருவோம்|கொடுப்போம்|வழங்கப்படும்)",
]
_COMPILED = [re.compile(p, re.IGNORECASE) for p in PROMISE_PATTERNS]


def violates(text: str) -> str | None:
    """Return the matched snippet if `text` makes a forbidden promise, else None."""
    for rx in _COMPILED:
        m = rx.search(text)
        if m:
            return m.group(0)
    return None
