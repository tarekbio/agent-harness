"""Settings from the environment (and an optional .env file). Keys are read here and nowhere else."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path) -> None:
    """Minimal .env reader: KEY=VALUE lines, # comments. Real environment variables win."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    provider: str = "replay"
    openrouter_api_key: str = ""
    openrouter_model: str = "z-ai/glm-5.3-flash"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    copilot_model: str = ""
    max_calls: int = 100
    max_usd: float = 0.50
    reserve_usd: float = 0.002
    otlp_endpoint: str = ""

    def __repr__(self) -> str:  # never print a key
        return f"Settings(provider={self.provider!r}, openrouter_model={self.openrouter_model!r}, max_calls={self.max_calls}, max_usd={self.max_usd})"


def load_settings(**overrides) -> Settings:
    _load_dotenv(Path.cwd() / ".env")
    env = os.environ
    s = Settings(
        provider=env.get("HARNESS_PROVIDER") or "replay",
        openrouter_api_key=env.get("OPENROUTER_API_KEY", ""),
        openrouter_model=env.get("OPENROUTER_MODEL") or Settings.openrouter_model,
        openrouter_base_url=env.get("OPENROUTER_BASE_URL") or Settings.openrouter_base_url,
        copilot_model=env.get("COPILOT_MODEL", ""),
        max_calls=int(env.get("HARNESS_MAX_CALLS") or Settings.max_calls),
        max_usd=float(env.get("HARNESS_MAX_USD") or Settings.max_usd),
        reserve_usd=float(env.get("HARNESS_RESERVE_USD") or Settings.reserve_usd),
        otlp_endpoint=env.get("OTEL_EXPORTER_OTLP_ENDPOINT", ""),
    )
    return Settings(**{**s.__dict__, **{k: v for k, v in overrides.items() if v is not None}})
