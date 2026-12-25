"""Pincode checks (M3, and the serviceability bonus).

1. Do we deliver there? Only the TMS knows (GET /v1/pincodes/...), and it refuses an address with any other pincode.
2. Does it exist? data/pincodes.txt has every pincode of India Post with its district and state. We use it for the names
   of places, to tell a typo from an area we don't serve, and when the TMS is down.
3. Is it far from the old address? The first three digits are the India Post sorting district. If they differ, we show
   the customer both places before they confirm, and ops get a flag.
"""
import functools
from pathlib import Path

from app.tms import adapter
from app.tms.client import TMSClient

DATA = Path(__file__).resolve().parent.parent.parent / "data"


@functools.cache
def _directory() -> dict[str, tuple[str, str]]:
    """pincode -> (state, district). About 20,000 entries, read once."""
    places = {}
    for line in (DATA / "pincodes.txt").read_text(encoding="utf-8").splitlines():
        if not line.startswith("#"):
            state, district, pins = line.split("|")
            for pin in pins.split():
                places[pin] = (state, district)
    return places


def exists(pin: str | None) -> bool:
    return pin in _directory()


def place(pin: str | None) -> str:
    """ "560034" -> "Bengaluru Urban, Karnataka". Empty if we don't know."""
    state, district = _directory().get(pin or "", ("", ""))
    return district if state in district else f"{district}, {state}"


def district(pin: str) -> str | None:
    return _directory().get(pin, ("", ""))[1] or None


def is_far(pin: str, original: str | None) -> bool:
    return bool(original) and pin[:3] != original[:3]


def serviceable(pin: str, client: TMSClient) -> bool | None:
    """None: the TMS is down. Then a pincode that exists has to be good enough, and the write will tell."""
    return adapter.check_serviceable(client, pin)
