"""Pincode checks (M3, and the serviceability bonus).

1. Does it exist? data/pincodes.txt has every pincode of India Post with its district and state.
2. Is it far from the old address? The first three digits are the India Post sorting district. If they differ,
   we show the customer both places before they confirm, and ops get a flag.
3. Do we deliver there? The TMS knows best. If it can't tell us, we use data/unserviceable_pincodes.txt
   (if there is one), and otherwise assume yes: a wrong "no" would lose a parcel we could have saved.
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


@functools.cache
def _no_delivery() -> frozenset[str]:
    path = DATA / "unserviceable_pincodes.txt"
    return frozenset(path.read_text(encoding="utf-8").split()) if path.exists() else frozenset()


def exists(pin: str | None) -> bool:
    return pin in _directory()


def place(pin: str | None) -> str:
    """ "560034" -> "Bengaluru Urban, Karnataka". Empty if we don't know."""
    state, district = _directory().get(pin or "", ("", ""))
    return district if state in district else f"{district}, {state}"


def is_far(pin: str, original: str | None) -> bool:
    return exists(original) and pin[:3] != original[:3]


def serviceable(pin: str, client: TMSClient) -> bool:
    answer = adapter.check_serviceable(client, pin)
    return pin not in _no_delivery() if answer is None else answer
