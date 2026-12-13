"""The OpenRouter and Copilot SDK providers, run for real against a fake endpoint on localhost."""
import json

import pytest

from agent_harness.agent import PriceAgent, Task
from agent_harness.providers.openrouter import OpenRouterProvider

from .fake_openai import FakeOpenAI

HTML = "<h1>Galaxy A56 5G (8GB/256GB)</h1><p>Price: ৳47,999</p><p>In Stock</p>"
TASK = Task(case_id="t", phone="Samsung Galaxy A56 5G", variant="8GB/256GB", ram=8, storage=256, reference_price=47000)
ANSWER = json.dumps({"price": 47999, "in_stock": True, "confidence": 0.9, "evidence": "Price: ৳47,999"}, ensure_ascii=False)


def test_openrouter_against_local_endpoint():
    with FakeOpenAI(ANSWER) as fake:
        res = PriceAgent(OpenRouterProvider("sk-test", "fake/model", fake.base_url)).read(TASK, HTML)
    assert res.decision == "write" and res.cost_usd == 0.0001 and res.input_tokens == 100
    req = fake.requests[0]
    assert req["path"] == "/v1/chat/completions" and req["auth"] == "Bearer sk-test"
    assert req["body"]["response_format"]["type"] == "json_schema"


def test_copilot_sdk_against_local_endpoint():
    pytest.importorskip("copilot", reason='Copilot SDK not installed: pip install -e ".[copilot]"')
    from agent_harness.providers.copilot import CopilotProvider

    with FakeOpenAI(ANSWER) as fake:
        p = CopilotProvider("sk-test", "fake/model", base_url=fake.base_url, timeout_s=90)
        try:
            res = PriceAgent(p).read(TASK, HTML)
        finally:
            p.close()
    assert res.decision == "write", res
    body = fake.requests[-1]["body"]
    assert not body.get("tools"), "the model must get no tools"
    assert body["messages"][0]["role"] == "system" and body["messages"][0]["content"].startswith("You read the price")
