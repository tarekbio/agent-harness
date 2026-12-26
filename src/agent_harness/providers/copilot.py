"""GitHub Copilot SDK: the Copilot agent runtime, with OpenRouter as the model provider (bring your own key).

Optional: `pip install -e ".[copilot]"`. The SDK is imported only when this provider is used.
Each reading runs in its own session with no tools, so the model can only answer.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
import time

from .base import ModelReply, ProviderError


class CopilotProvider:
    name = "copilot"
    dollar_limit = False  # the SDK does not report cost here and may retry by itself

    def __init__(self, api_key: str, model: str, base_url: str = "https://openrouter.ai/api/v1", timeout_s: float = 90.0) -> None:
        if not api_key:
            raise ProviderError("the copilot provider uses OpenRouter as its model provider: set OPENROUTER_API_KEY")
        try:
            import copilot  # noqa: F401
        except ImportError as e:
            raise ProviderError('the Copilot SDK is not installed: pip install -e ".[copilot]"') from e
        self.model = model
        self.timeout_s = timeout_s
        self._provider = {"type": "openai", "base_url": base_url, "wire_api": "completions", "api_key": api_key}
        self._loop = asyncio.new_event_loop()
        self._client = None
        self._home: str | None = None

    async def _start(self):
        from copilot import CopilotClient

        # "empty" mode keeps no state in ~/.copilot: this provider gets its own throwaway folder
        self._home = tempfile.mkdtemp(prefix="agent-harness-copilot-")
        client = CopilotClient(mode="empty", log_level="warning", base_directory=self._home)
        await client.start()
        return client

    async def _ask(self, system: str, prompt: str, schema: dict) -> str:
        from copilot.generated.rpc import PermissionDecisionReject

        if self._client is None:
            self._client = await self._start()

        def deny(request, invocation):  # no tools are offered; anything that asks is refused
            return PermissionDecisionReject(feedback="tools are not available in this harness")

        session = await self._client.create_session(
            model=self.model,
            provider=self._provider,
            system_message={"mode": "replace", "content": system},
            available_tools=[],
            on_permission_request=deny,
            streaming=False,
        )
        try:
            event = await session.send_and_wait(prompt, response_schema=schema, timeout=self.timeout_s)
        finally:
            await session.disconnect()
        content = getattr(getattr(event, "data", None), "content", None) if event is not None else None
        if content is None:
            raise ProviderError("copilot: no assistant message")
        return content if isinstance(content, str) else json.dumps(content)

    def complete(self, messages: list[dict], schema: dict, *, case_id: str, attempt: int) -> ModelReply:
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        prompt = "\n\n".join(m["content"] for m in messages if m["role"] != "system")
        started = time.perf_counter()
        try:
            text = self._loop.run_until_complete(self._ask(system, prompt, schema))
        except ProviderError:
            raise
        except Exception as e:
            raise ProviderError(f"copilot: {type(e).__name__}: {e}") from e
        # The SDK reports usage through session events; this provider does not collect it yet.
        return ModelReply(text=text, model=self.model, latency_ms=round((time.perf_counter() - started) * 1000, 1))

    def close(self) -> None:
        if self._client is not None:
            self._loop.run_until_complete(self._client.stop())
            self._client = None
        self._loop.close()
        if self._home:
            shutil.rmtree(self._home, ignore_errors=True)
