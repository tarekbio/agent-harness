"""Tracing with no content: ids, decisions, token counts, costs and timings. Never page text or prompts.

With the `tracing` extra installed and OTEL_EXPORTER_OTLP_ENDPOINT set (Langfuse, Jaeger, any OTLP
collector), spans are exported. Otherwise this is a no-op and costs nothing.
"""
from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator
from typing import Any

_tracer = None


def _get_tracer():
    global _tracer
    if _tracer is not None or not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return _tracer
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        return None
    provider = TracerProvider(resource=Resource.create({"service.name": "agent-harness"}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    _tracer = trace.get_tracer("agent-harness")
    return _tracer


ALLOWED = (str, int, float, bool)


class _Span:
    def __init__(self, span) -> None:
        self._span = span
        self.attrs: dict[str, Any] = {}

    def set(self, **attrs: Any) -> None:
        for k, v in attrs.items():
            if v is None or not isinstance(v, ALLOWED):
                continue
            if isinstance(v, str) and len(v) > 80:  # long strings are content, not metadata
                continue
            self.attrs[k] = v
            if self._span is not None:
                self._span.set_attribute(f"harness.{k}", v)


@contextlib.contextmanager
def span(name: str, **attrs: Any) -> Iterator[_Span]:
    tracer = _get_tracer()
    if tracer is None:
        s = _Span(None)
        s.set(**attrs)
        yield s
        return
    with tracer.start_as_current_span(name) as otel:
        s = _Span(otel)
        s.set(**attrs)
        yield s


def flush() -> None:
    if _tracer is None:
        return
    from opentelemetry import trace

    provider = trace.get_tracer_provider()
    if hasattr(provider, "force_flush"):
        provider.force_flush()
