"""The optional model: asked only when the rules can't read a message, sees no personal data, can't say YES."""
import httpx
import pytest

from app import db
from app.agent import nlu
from app.config import settings
from app.models import LlmCall
from tests.helpers import chat, day, say, writes


class FakeLLM:
    """Stands in for the HTTP call. `answers` is a JSON string, or a dict {model: status or JSON string}."""

    def __init__(self, answers):
        self.answers, self.prompts, self.models = answers, [], []

    def __call__(self, url, headers=None, json=None, timeout=None):
        self.prompts.append(json["messages"][-1]["content"])
        self.models.append(json["model"])
        answer = self.answers[json["model"]] if isinstance(self.answers, dict) else self.answers
        request = httpx.Request("POST", url)
        if isinstance(answer, int):
            return httpx.Response(answer, request=request)
        return httpx.Response(200, request=request, json={
            "choices": [{"message": {"content": answer}}], "usage": {"prompt_tokens": 300, "completion_tokens": 40}})


@pytest.fixture
def use(monkeypatch):
    def install(answers, models="open-model"):
        fake = FakeLLM(answers)
        monkeypatch.setattr(settings, "llm_base_url", "http://llm.test/v1")
        monkeypatch.setattr(settings, "llm_model", models)
        monkeypatch.setattr(settings, "llm_inr_per_1k_input", 0.05)
        monkeypatch.setattr(nlu.httpx, "post", fake)
        return fake
    return install


NOTHING_KNOWN = "there is a function at my place these days"
UNCLEAR = "Rahul here, call 9876543210, sometime once I am back home"


def test_model_fills_the_gap_and_sees_no_personal_data(app_client, tms_key, use):
    fake = use('{"intent":"slot","date":"%s","window":"evening"}' % day(2))
    _, reply = chat(app_client, "DLV100004", tms_key, UNCLEAR)
    assert "evening" in reply and "YES" in reply
    assert "Rahul" not in fake.prompts[0] and "9876543210" not in fake.prompts[0] and "[PHONE_1]" in fake.prompts[0]
    with db.SessionLocal() as s:
        call = s.query(LlmCall).one()
        assert call.ok and call.cost_inr > 0


def test_model_may_say_today(app_client, tms_key, use):
    use('{"intent":"slot","date":"%s","window":"evening"}' % day(0))
    chat(app_client, "DLV100004", tms_key, UNCLEAR, "yes")
    assert writes(tms_key)[0]["body"]["date"] == day(0).isoformat()


def test_model_is_not_asked_when_the_rules_are_enough(app_client, tms_key, use):
    fake = use("{}")
    chat(app_client, "DLV100004", tms_key, "tomorrow evening", "yes", "thanks", "STOP")
    assert fake.prompts == []


def test_model_never_sees_an_address(app_client, tms_key, use):
    fake = use("{}")
    chat(app_client, "DLV100005", tms_key, "Shanti Kunj behind the old mill", "my neighbour Suresh knows the number, ask him", "600040")
    chat(app_client, "DLV100009", tms_key, "Flat 4, Lake Road, Anna Nagar 600040, tomorrow or friday")  # unsure, but an address
    assert fake.prompts == []


def test_model_cannot_say_yes_for_the_customer(app_client, tms_key, use):
    use('{"intent":"yes","date":null,"window":null}')
    _, reply = chat(app_client, "DLV100004", tms_key, "tomorrow evening", "that would be lovely indeed my friend")
    assert writes(tms_key) == [] and "YES" in reply
    # nor in other words: "refuse" while we ask whether to send it back, "send_again" while a new date is on the table
    use('{"intent":"refuse","date":null,"window":null}')
    chat(app_client, "DLV100007", tms_key, "cancel it", "that would be lovely indeed my friend")
    use('{"intent":"send_again","date":null,"window":null}')
    chat(app_client, "DLV100004", tms_key, "tomorrow evening", "that would be lovely indeed my friend")
    assert writes(tms_key) == []


def test_busy_model_is_rested_and_the_next_one_is_used(app_client, tms_key, use):
    fake = use({"big": 429, "small": '{"intent":"slot","date":null,"window":"morning"}'}, models="big, small")
    cid, reply = chat(app_client, "DLV100004", tms_key, UNCLEAR)
    assert "morning" in reply and fake.models == ["big", "small"]
    say(app_client, cid, NOTHING_KNOWN)
    assert fake.models == ["big", "small", "small"]  # "big" is still resting


@pytest.mark.parametrize("answer", [500, "I think the customer wants tomorrow", '{"date": "2020-01-01", "window": "midnight"}', '["a list"]'])
def test_useless_answers_change_nothing(app_client, tms_key, use, answer):
    use(answer)
    _, reply = chat(app_client, "DLV100004", tms_key, UNCLEAR)
    assert "Which day" in reply and writes(tms_key) == []


def test_calls_per_chat_are_limited(app_client, tms_key, use):
    fake = use('{"intent":"other"}')
    chat(app_client, "DLV100004", tms_key, *[NOTHING_KNOWN] * 10)
    assert len(fake.prompts) == settings.llm_max_calls_per_chat
