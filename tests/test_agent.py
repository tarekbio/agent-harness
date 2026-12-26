import json

import httpx
import pytest

from agent_harness.agent import PriceAgent, Task, build_messages
from agent_harness.budget import Budget, BudgetExceeded
from agent_harness.config import Settings, load_settings
from agent_harness.page import read_page
from agent_harness.providers.base import ModelReply, ProviderError, prompt_sha
from agent_harness.providers.openrouter import OpenRouterProvider
from agent_harness.providers.replay import RecordingProvider, ReplayProvider
from agent_harness.review import ReviewQueue

HTML = "<h1>Galaxy A56 5G (8GB/256GB)</h1><p>Price: ৳47,999</p><p>In Stock</p>"
TASK = Task(case_id="t1", phone="Samsung Galaxy A56 5G", variant="8GB/256GB", ram=8, storage=256, reference_price=47000)


class Scripted:
    name = "scripted"

    def __init__(self, *texts, cost=0.001):
        self.texts = list(texts)
        self.calls = 0
        self.cost = cost

    def complete(self, messages, schema, *, case_id, attempt):
        self.calls += 1
        return ModelReply(text=self.texts[attempt], model="m", input_tokens=10, output_tokens=5, cost_usd=self.cost, latency_ms=3)


def j(**kw):
    base = {"price": 47999, "in_stock": True, "confidence": 0.9, "evidence": "Price: ৳47,999"}
    return json.dumps({**base, **kw}, ensure_ascii=False)


def test_write_and_usage_summed():
    res = PriceAgent(Scripted(j())).read(TASK, HTML)
    assert res.decision == "write" and res.reason is None and res.input_tokens == 10


def test_retry_after_invalid_json_then_write():
    p = Scripted("sure! the price is 47999", j())
    res = PriceAgent(p).read(TASK, HTML)
    assert (res.decision, res.attempts, p.calls) == ("write", 2, 2)
    assert res.cost_usd == pytest.approx(0.002)


def test_two_invalid_answers_abstain():
    res = PriceAgent(Scripted("nope", "still nope")).read(TASK, HTML)
    assert res.decision == "invalid" and res.reason == "invalid_json" and not res.valid_json


@pytest.mark.parametrize("bad", [
    j(price=47999.4), j(price="47999"), j(price=True), j(price=[1]), j(price=0), j(price=10**400), j(confidence=7), j(confidence="0.9"),
    j(in_stock="yes"), j(evidence=None), j(note="extra"), j(price=123, in_stock=False), '{"price": 1e999, "in_stock": true}',
    j(confidence=float("nan")), '{"price": 47999}', "[]", "5", "null", "[" * 100000,
    '{"price": 1, "price": 47999, "in_stock": true, "confidence": 0.9, "evidence": "Price: ৳47,999"}',
])
def test_an_answer_that_breaks_the_schema_is_invalid(bad):
    res = PriceAgent(Scripted(bad, bad)).read(TASK, HTML)
    assert res.decision == "invalid" and res.reason in ("invalid_json", "invalid_fields") and res.reading is None


def test_a_whole_number_written_as_a_float_is_fine():
    assert PriceAgent(Scripted(j(price=47999.0))).read(TASK, HTML).reading["price"] == 47999


def test_a_budget_stop_after_an_invalid_answer_is_no_invalid_answer():
    res = PriceAgent(Scripted("nope", j()), Budget(max_calls=1)).read(TASK, HTML)
    assert (res.decision, res.reason) == ("abstain", "budget")


def test_code_fenced_json_is_accepted():
    assert PriceAgent(Scripted("```json\n" + j() + "\n```")).read(TASK, HTML).decision == "write"


def test_deviation_goes_to_review():
    t = Task(**{**TASK.__dict__, "reference_price": 120000})
    assert PriceAgent(Scripted(j())).read(t, HTML).decision == "review"


def test_budget_stops_before_the_call():
    p = Scripted(j())
    res = PriceAgent(p, Budget(max_calls=0)).read(TASK, HTML)
    assert res.reason == "budget" and p.calls == 0
    b = Budget(max_calls=10, max_usd=0.01, reserve_usd=0.004)
    b.reserve(); b.charge(0.007)
    with pytest.raises(BudgetExceeded):
        b.reserve()


def test_provider_error_abstains():
    class Broken:
        name = "broken"

        def complete(self, *a, **k):
            raise ProviderError("down")

    assert PriceAgent(Broken()).read(TASK, HTML).reason == "provider_error"


def test_replay_refuses_a_stale_recording(tmp_path):
    msgs = build_messages(TASK, read_page(HTML))
    (tmp_path / "t1.json").write_text(json.dumps({"prompt_sha": "0" * 16, "replies": [{"text": j()}]}))
    with pytest.raises(ProviderError, match="different prompt"):
        ReplayProvider(tmp_path).complete(msgs, {}, case_id="t1", attempt=0)
    (tmp_path / "t1.json").write_text(json.dumps({"prompt_sha": prompt_sha(msgs), "replies": [{"text": j()}]}))
    assert ReplayProvider(tmp_path).complete(msgs, {}, case_id="t1", attempt=0).text == j()


def test_recording_round_trip(tmp_path):
    rec = RecordingProvider(Scripted("bad", j()), tmp_path, "test")
    first = PriceAgent(rec).read(TASK, HTML)
    again = PriceAgent(ReplayProvider(tmp_path)).read(TASK, HTML)
    assert first.decision == again.decision == "write" and again.attempts == 2


def test_openrouter_request_shape_without_network():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"model": "x/y", "choices": [{"message": {"content": j()}}],
                                         "usage": {"prompt_tokens": 100, "completion_tokens": 20, "cost": 0.0001}})

    p = OpenRouterProvider("sk-test", "x/y")
    p._client = httpx.Client(base_url="https://openrouter.test/api/v1", transport=httpx.MockTransport(handler),
                             headers=p._client.headers)
    res = PriceAgent(p).read(TASK, HTML)
    assert res.decision == "write" and res.cost_usd == 0.0001
    assert seen["auth"] == "Bearer sk-test"
    assert seen["body"]["response_format"]["json_schema"]["strict"] is True


def test_settings_never_print_the_key(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-very-secret")
    s = load_settings()
    assert "very-secret" not in repr(s) and "very-secret" not in str(s)
    assert Settings().provider == "replay"


def test_review_queue(tmp_path):
    q = ReviewQueue(tmp_path / "q.jsonl")
    item = q.add({"phone": "A56"}, {"price": 9999}, "deviation")
    assert [i["id"] for i in q.list()] == [item]
    assert q.decide(item, approve=True)["status"] == "approved"
    assert q.list() == []
    with pytest.raises(ValueError):
        q.decide(item, approve=False)
