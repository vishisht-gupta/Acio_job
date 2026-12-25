"""Personal data stays here (M6).

Vault            replaces personal data with tokens like [PHONE_1] before a text goes to an LLM.
LogFormatter     masks phone numbers, emails and chat links in every log line, stack traces included.
"""
import logging
import re

PHONE = re.compile(r"(?<!\d)(?:\+?91[\-\s]?)?[6-9]\d{4}[\-\s]?\d{5}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
HOUSE = re.compile(r"\b(?:flat|house|h\.?\s?no\.?|door|plot|room|shop|apt|apartment|block|#)\s*(?:no\.?|number)?\s*[:\-]?\s*([a-z]?\d+[a-z]?(?:[/\-]\d+[a-z]?)?)", re.I)
LONG_NUMBER = re.compile(r"\d[\d\s-]{3,}\d")  # pincodes, order numbers, anything with 5 digits or more
CHAT_LINK = re.compile(r"(/c/|/api/chat/)[^\s/?\"]+")


class Vault:
    """One message, one vault. The model gets the tokens; only we know what they stand for."""

    def __init__(self, known_names: list[str] | None = None, codes: list[str] | None = None):
        self.map: dict[str, str] = {}
        self.names = [part for name in (known_names or []) for part in name.split() if len(part) >= 3]
        self.codes = [c for c in (codes or []) if c]

    def _token(self, kind: str, value: str) -> str:
        for token, known in self.map.items():
            if known == value and token.startswith(f"[{kind}_"):
                return token
        token = f"[{kind}_{sum(k.startswith(f'[{kind}_') for k in self.map) + 1}]"
        self.map[token] = value
        return token

    def mask(self, text: str) -> str:
        for code in self.codes:
            text = re.sub(re.escape(code), lambda m: self._token("ORDER", m.group(0)), text, flags=re.I)
        text = PHONE.sub(lambda m: self._token("PHONE", m.group(0)), text)
        text = EMAIL.sub(lambda m: self._token("EMAIL", m.group(0)), text)
        text = HOUSE.sub(lambda m: m.group(0).replace(m.group(1), self._token("HNO", m.group(1))), text)
        text = LONG_NUMBER.sub(lambda m: self._token("NUMBER", m.group(0)), text)
        for name in self.names:
            text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", lambda m: self._token("NAME", m.group(0)), text, flags=re.I)
        return text


def mask_for_logs(text: str) -> str:
    text = PHONE.sub(lambda m: m.group(0)[:2] + "xxxxxx" + m.group(0)[-2:], text)
    text = EMAIL.sub("[email]", text)
    return CHAT_LINK.sub(r"\1[token]", text)


def mask_phone(phone: str | None) -> str:
    digits = "".join(c for c in phone or "" if c.isdigit())
    return digits[:2] + "x" * max(0, len(digits) - 4) + digits[-2:]


class LogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return mask_for_logs(super().format(record))
