"""Model providers. `make_provider` picks one from settings; replay is the default and needs no key."""
from __future__ import annotations

from ..config import ROOT, Settings
from .base import ModelReply, Provider, ProviderError, prompt_sha
from .replay import RecordingProvider, ReplayProvider

DEFAULT_REPLAY = ROOT / "recordings" / "replay"

__all__ = ["DEFAULT_REPLAY", "ModelReply", "Provider", "ProviderError", "make_provider", "prompt_sha"]


def make_provider(settings: Settings, *, replay_dir: str | None = None, record_dir: str | None = None):
    name = settings.provider
    if name == "replay":
        return ReplayProvider(replay_dir or DEFAULT_REPLAY)
    if name == "openrouter":
        from .openrouter import OpenRouterProvider

        p = OpenRouterProvider(settings.openrouter_api_key, settings.openrouter_model, settings.openrouter_base_url)
        source = f"openrouter:{settings.openrouter_model}"
    elif name == "copilot":
        from .copilot import CopilotProvider

        model = settings.copilot_model or settings.openrouter_model
        p = CopilotProvider(settings.openrouter_api_key, model, settings.openrouter_base_url)
        source = f"copilot+openrouter:{model}"
    else:
        raise ProviderError(f"unknown provider {name!r}: use replay, openrouter or copilot")
    return RecordingProvider(p, record_dir, source) if record_dir else p
