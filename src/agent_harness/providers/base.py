from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Protocol


@dataclass
class ModelReply:
    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    latency_ms: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class ProviderError(RuntimeError):
    pass


class Provider(Protocol):
    name: str

    def complete(self, messages: list[dict], schema: dict, *, case_id: str, attempt: int) -> ModelReply: ...


def prompt_sha(messages: list[dict]) -> str:
    """Fingerprint of a prompt, so a replay notices when the prompt it was recorded for has changed."""
    return hashlib.sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
