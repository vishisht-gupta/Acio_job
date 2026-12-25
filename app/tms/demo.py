"""A demo TMS inside the app, so that the live link shows the whole flow even when Dellivery's sandbox is down.

On with DEMO_TMS=true. The key "demo" then belongs to the mock TMS (mock_tms/app.py), which runs in this process.
Every other key, and so the organisers' tests, still goes to the real sandbox at TMS_BASE_URL. Without a
TMS_API_KEY the console uses the demo TMS too.
"""
import asyncio
import functools

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import OptOut, Shipment
from app.security import tenant_ref

KEY = "demo"
CHATS = 12                   # so many failed deliveries come in by themselves
LOSES_ANSWERS = "DLV100012"  # the TMS does what we ask for this parcel, but its answers never arrive
PARCELS = {                  # the console offers these to everybody who wants to play the customer
    LOSES_ANSWERS: "Customer unreachable, Hinglish. The TMS loses its answers",
    "DLV100013": "Address problem, Tamil",
    "DLV100014": "Says they didn't order it, Hindi",
    "DLV100015": "Refused at the door, English",
    "DLV100056": "Had no cash, Hinglish. Can pay online",
}


def is_demo(api_key: str | None) -> bool:
    return settings.demo_tms and api_key == KEY


def console_key() -> str:
    """The key for everything that starts in the console, by webhook or by polling."""
    return settings.tms_api_key or (KEY if settings.demo_tms else "")


class InThisProcess(httpx.BaseTransport):
    """Hands a request straight to an ASGI app, without a network."""

    def __init__(self, app):
        self.asgi = httpx.ASGITransport(app=app, raise_app_exceptions=False)  # a crash is a 500, as on a real server

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        async def call():
            response = await self.asgi.handle_async_request(request)
            return httpx.Response(response.status_code, headers=response.headers, content=await response.aread())
        return asyncio.run(call())


@functools.cache
def http() -> httpx.Client:
    from mock_tms import app as mock
    return httpx.Client(base_url="http://demo-tms", transport=InThisProcess(mock.app))


def switch_on():
    """Make the mock predictable and lock everybody out who doesn't use our key. -> the mock, for main.py to mount"""
    from mock_tms import app as mock
    mock.CHAOS.update(error_rate=0.0, lost_response_rate=0.0, lose_answer_for=LOSES_ANSWERS, only_key=KEY)
    return mock.app


def start_over(s: Session, awb: str) -> None:
    """Every visitor finds the parcel as it was: nothing booked yet, and no STOP from the visitor before."""
    from mock_tms import app as mock
    mock.start_over(KEY, awb)
    ours = select(Shipment.phone_hash).where(Shipment.tenant_ref == tenant_ref(KEY), Shipment.awb == awb)
    s.execute(delete(OptOut).where(OptOut.tenant_ref == tenant_ref(KEY), OptOut.phone_hash.in_(ours)).execution_options(synchronize_session=False))
    s.commit()
