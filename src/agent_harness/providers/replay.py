"""Replay recorded model answers: deterministic, offline, free. The default provider.

A recording is `recordings/<set>/<case_id>.json`:
    {"prompt_sha": "...", "source": "...", "replies": [{"text": "...", "model": "...", ...}, ...]}
`replies[n]` answers attempt n. When the prompt the agent builds no longer matches
`prompt_sha`, the replay refuses: the recording is stale and must be recorded again.
"""
from __future__ import annotations

import json
from pathlib import Path

from .base import ModelReply, ProviderError, prompt_sha


class ReplayProvider:
    name = "replay"
    offline = True

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory)
        if not self.directory.is_dir():
            raise ProviderError(f"no recordings at {self.directory}")

    def complete(self, messages: list[dict], schema: dict, *, case_id: str, attempt: int) -> ModelReply:
        path = self.directory / f"{case_id}.json"
        if not path.is_file():
            raise ProviderError(f"no recording for case {case_id} in {self.directory}")
        rec = json.loads(path.read_text(encoding="utf-8"))
        want = rec.get("prompt_sha")
        if want and attempt == 0 and want != prompt_sha(messages):
            raise ProviderError(f"recording {path.name} was made for a different prompt; record it again")
        replies = rec.get("replies") or []
        if attempt >= len(replies):
            raise ProviderError(f"recording {path.name} has no reply for attempt {attempt + 1}")
        r = replies[attempt]
        return ModelReply(text=r["text"], model=r.get("model", "replay"), input_tokens=r.get("input_tokens"),
                          output_tokens=r.get("output_tokens"), cost_usd=r.get("cost_usd"), latency_ms=r.get("latency_ms"))


class RecordingProvider:
    """Wraps a real provider and saves every reply, so the run can be replayed offline later."""

    def __init__(self, inner, directory: str | Path, source: str) -> None:
        self.inner = inner
        self.name = f"{inner.name}+record"
        self.offline = getattr(inner, "offline", False)
        self.dollar_limit = getattr(inner, "dollar_limit", True)
        self.directory = Path(directory)
        self.source = source
        self._open: dict[str, dict] = {}

    def complete(self, messages: list[dict], schema: dict, *, case_id: str, attempt: int) -> ModelReply:
        reply = self.inner.complete(messages, schema, case_id=case_id, attempt=attempt)
        rec = self._open.setdefault(case_id, {"prompt_sha": prompt_sha(messages), "source": self.source, "replies": []})
        rec["replies"].append(reply.to_dict())
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / f"{case_id}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return reply
