"""Test setup: a throwaway database, the hostile mock TMS plugged in, no real sleeping.

SQLite by default. To run everything on Postgres, as in production:
    TEST_DATABASE_URL=postgresql://user:pass@localhost/test pytest
"""
import os
import tempfile
from datetime import datetime

os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tempfile.mktemp(suffix='.db')}"
os.environ.update(EVAL_HOOKS_ENABLED="true", SCHEDULER_ENABLED="false", LLM_BASE_URL="", TMS_API_KEY="", WEBHOOK_SECRET="",
                  DAY_STARTS_AT="0", DAY_ENDS_AT="24")  # tests may run at night

import pytest
from fastapi.testclient import TestClient

from app import brands, db
from app.agent import nlu
from app.config import settings
from app.tms import client as tms_client
from app.tms.ratelimit import reset_limiters
from mock_tms import app as mock

settings.tms_rpm = 100_000
NOW = datetime(2026, 12, 22, 10, 0, tzinfo=db.IST)  # a Tuesday morning: no Sunday in the next days, whenever the tests run


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    db.init_db()
    db.Base.metadata.drop_all(db.engine)
    db.init_db()
    with db.SessionLocal() as s:
        brands.seed(s)
    mock.reset()  # no chaos unless a test asks for it
    reset_limiters()
    tms_client.reset_breakers()
    nlu._resting.clear()
    monkeypatch.setattr(db, "now_ist", lambda: NOW)
    monkeypatch.setattr(mock, "today", lambda: NOW.date())
    monkeypatch.setattr(tms_client, "http_factory", lambda base_url: TestClient(mock.app, base_url="http://tms"))
    monkeypatch.setattr(tms_client, "sleep_fn", lambda seconds: None)


@pytest.fixture
def tms_key():
    return "sk_test_unit"


@pytest.fixture
def app_client():
    from app.main import app
    with TestClient(app) as c:
        yield c
