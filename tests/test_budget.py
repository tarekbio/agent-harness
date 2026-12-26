import json
import threading

import httpx
import pytest

from agent_harness import agent
from agent_harness.agent import PriceAgent, Task
from agent_harness.budget import Budget, BudgetExceeded
from agent_harness.providers.base import ModelReply, RetryableError
from agent_harness.providers.openrouter import OpenRouterProvider
from agent_harness.providers.replay import RecordingProvider, ReplayProvider

HTML = "<h1>Galaxy A56 5G (8GB/256GB)</h1><p>Price: ৳47,999</p><p>In Stock</p>"
TASK = Task(case_id="t", phone="Samsung Galaxy A56 5G", variant="8GB/256GB", ram=8, storage=256, reference_price=47000)
ANSWER = json.dumps({"price": 47999, "in_stock": True, "confidence": 0.9, "evidence": "Price: ৳47,999"}, ensure_ascii=False)


class Answers:
    name = "answers"

    def __init__(self, cost):
        self.cost, self.sent = cost, 0

    def complete(self, *a, **k):
        self.sent += 1
        return ModelReply(text=ANSWER, model="m", cost_usd=self.cost)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(agent.time, "sleep", lambda s: None)


def test_threads_never_hold_more_than_the_limit():
    b = Budget(max_calls=1000, max_usd=0.01, reserve_usd=0.002)
    held, refused, start = [], [], threading.Barrier(50)

    def work():
        start.wait()
        try:
            held.append(b.reserve())
        except BudgetExceeded:
            refused.append(1)

    threads = [threading.Thread(target=work) for _ in range(50)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert (len(held), len(refused), b.held_usd) == (5, 45, 0.01)
    assert len(set(held)) == 5


def test_a_cheap_request_gives_the_rest_of_its_hold_back():
    b = Budget(max_usd=0.004, reserve_usd=0.002)
    for _ in range(20):
        b.settle(b.reserve(), 0.0001)
    assert b.billed_usd == 0.002 and b.estimated_usd == 0 and b.held_usd == 0


def test_settling_twice_changes_nothing():
    b = Budget()
    one = b.reserve()
    for cost in (0.001, 0.5, None):
        b.settle(one, cost)
    b.settle(999, 0.5)
    assert b.billed_usd == 0.001 and b.estimated_usd == 0 and not b.stopped


@pytest.mark.parametrize("cost", [None, -1, float("nan"), float("inf"), "0.1", True, 1e300])
def test_an_unusable_cost_counts_as_the_full_hold_and_is_called_an_estimate(cost):
    b = Budget(reserve_usd=0.002)
    b.settle(b.reserve(), cost)
    assert b.billed_usd == 0 and b.estimated_usd == 0.002 and "estimated" in b.summary()


def test_a_request_above_its_hold_stops_everything_after_it():
    b = Budget(max_usd=1, reserve_usd=0.002)
    on_its_way = b.reserve()
    b.settle(b.reserve(), 0.003)
    with pytest.raises(BudgetExceeded, match="more than"):
        b.reserve()
    b.settle(on_its_way, 0.001)     # still counted
    assert b.billed_usd == 0.004 and "Stopped" in b.summary()


@pytest.mark.parametrize("kw", [{"max_usd": float("nan")}, {"max_usd": -1}, {"reserve_usd": 0}, {"max_calls": -1}])
def test_limits_that_limit_nothing_are_refused(kw):
    with pytest.raises(ValueError):
        Budget(**kw)


def test_a_provider_without_a_cost_stops_at_the_dollar_limit():
    p, b = Answers(cost=None), Budget(max_calls=100, max_usd=0.01, reserve_usd=0.002)
    reasons = [PriceAgent(p, b).read(TASK, HTML).reason for _ in range(8)]
    assert p.sent == 5 and reasons == [None] * 5 + ["budget"] * 3


def test_every_http_attempt_has_its_own_reservation():
    replies = [httpx.Response(503), httpx.ConnectTimeout("slow"),
               httpx.Response(200, json={"choices": [{"message": {"content": ANSWER}}], "usage": {"cost": 0.0005}})]

    def handler(request):
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    p, b = OpenRouterProvider("sk-test", "x/y"), Budget(reserve_usd=0.002)
    p._client = httpx.Client(base_url="https://openrouter.test", transport=httpx.MockTransport(handler))
    assert PriceAgent(p, b).read(TASK, HTML).decision == "write"
    assert (b.calls, b.billed_usd, b.estimated_usd, b.held_usd) == (3, 0.0005, 0.004, 0)


def test_retries_stop_at_the_limit_too():
    class Down:
        name, sent = "down", 0

        def complete(self, *a, **k):
            self.sent += 1
            raise RetryableError("503")

    p = Down()
    assert PriceAgent(p, Budget(max_calls=2)).read(TASK, HTML).reason == "budget" and p.sent == 2
    p = Down()
    assert PriceAgent(p, Budget()).read(TASK, HTML).reason == "provider_error" and p.sent == 3


def test_a_crash_or_ctrl_c_settles_the_reservation():
    class Interrupted:
        name = "interrupted"

        def complete(self, *a, **k):
            raise KeyboardInterrupt

    b = Budget()
    with pytest.raises(KeyboardInterrupt):
        PriceAgent(Interrupted(), b).read(TASK, HTML)
    assert b.held_usd == 0 and b.estimated_usd == b.reserve_usd


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"choices": [5]}', b'{"choices": [{"message": {"content": "x"}}], "usage": 5}'])
def test_an_unreadable_http_answer_is_a_provider_error(body):
    p, b = OpenRouterProvider("sk-test", "x/y"), Budget()
    p._client = httpx.Client(base_url="https://openrouter.test",
                             transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body)))
    assert PriceAgent(p, b).read(TASK, HTML).reason == "provider_error" and b.estimated_usd == b.reserve_usd


def test_replaying_costs_nothing(tmp_path):
    PriceAgent(RecordingProvider(Answers(0.001), tmp_path, "test")).read(TASK, HTML)
    b = Budget(max_calls=0)
    assert PriceAgent(ReplayProvider(tmp_path), b).read(TASK, HTML).decision == "write" and b.calls == 0
