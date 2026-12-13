"""OpenRouter: one HTTP call per reading, any model it serves (open-source ones included)."""
from __future__ import annotations

import time

import httpx

from .base import ModelReply, ProviderError

RETRY_STATUS = {408, 429, 500, 502, 503, 504}


class OpenRouterProvider:
    name = "openrouter"

    def __init__(self, api_key: str, model: str, base_url: str = "https://openrouter.ai/api/v1", timeout_s: float = 60.0) -> None:
        if not api_key:
            raise ProviderError("OPENROUTER_API_KEY is not set (see .env.example)")
        self.model = model
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout_s,
            headers={"authorization": f"Bearer {api_key}", "x-title": "agent-harness"},
        )

    def complete(self, messages: list[dict], schema: dict, *, case_id: str, attempt: int) -> ModelReply:
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": 900,
            "response_format": {"type": "json_schema", "json_schema": {"name": "reading", "strict": True, "schema": schema}},
            "usage": {"include": True},
        }
        started = time.perf_counter()
        for retry in range(3):
            try:
                r = self._client.post("/chat/completions", json=body)
            except httpx.HTTPError as e:
                if retry == 2:
                    raise ProviderError(f"openrouter: {type(e).__name__}") from e
                time.sleep(2**retry)
                continue
            if r.status_code in RETRY_STATUS and retry < 2:
                time.sleep(2**retry)
                continue
            if r.status_code >= 400:
                raise ProviderError(f"openrouter: HTTP {r.status_code}")
            data = r.json()
            usage = data.get("usage") or {}
            text = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            return ModelReply(
                text=text,
                model=data.get("model") or self.model,
                input_tokens=usage.get("prompt_tokens"),
                output_tokens=usage.get("completion_tokens"),
                cost_usd=usage.get("cost"),
                latency_ms=round((time.perf_counter() - started) * 1000, 1),
            )
        raise ProviderError("openrouter: no answer")
