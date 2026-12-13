"""OpenTelemetry tracing and UI latency summary collector."""

from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Any, Iterator

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

_PROVIDER_INITIALIZED = False


def init_telemetry(service_name: str = "fasalsetu-ai") -> trace.Tracer:
    """Initialize OpenTelemetry TracerProvider once and return a tracer."""
    global _PROVIDER_INITIALIZED
    if not _PROVIDER_INITIALIZED:
        current = trace.get_tracer_provider()
        if not isinstance(current, TracerProvider):
            resource = Resource.create({"service.name": service_name})
            trace.set_tracer_provider(TracerProvider(resource=resource))
        _PROVIDER_INITIALIZED = True
    return trace.get_tracer(service_name)


class TraceCollector:
    """Collects structured stage latencies while emitting OpenTelemetry spans."""

    def __init__(self, service_name: str = "fasalsetu-ai") -> None:
        self.tracer = init_telemetry(service_name)
        self._spans: list[dict[str, Any]] = []

    @contextmanager
    def span(
        self,
        stage: str,
        attributes: dict[str, Any] | None = None,
    ) -> Iterator[dict[str, Any]]:
        """Time a pipeline stage, emit an OTel span, and record summary metadata."""
        entry: dict[str, Any] = {
            "stage": stage,
            "duration_ms": 0.0,
            "status": "ok",
        }
        if attributes:
            entry["attributes"] = dict(attributes)

        start = time.perf_counter()
        with self.tracer.start_as_current_span(stage) as otel_span:
            if attributes:
                for k, v in attributes.items():
                    if isinstance(v, (str, bool, int, float)):
                        otel_span.set_attribute(k, v)
            try:
                yield entry
            except Exception as exc:
                entry["status"] = "error"
                entry["error"] = str(exc)
                otel_span.set_attribute("error", True)
                otel_span.set_attribute("error.message", str(exc))
                raise
            finally:
                elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
                entry["duration_ms"] = elapsed_ms
                otel_span.set_attribute("fasalsetu.stage", stage)
                otel_span.set_attribute("fasalsetu.duration_ms", elapsed_ms)
                otel_span.set_attribute("fasalsetu.status", entry["status"])
                self._spans.append(entry)

    def add_recorded_span(
        self,
        stage: str,
        duration_ms: float,
        status: str = "ok",
        attributes: dict[str, Any] | None = None,
    ) -> None:
        """Append a pre-measured span (e.g., from an async subagent)."""
        entry: dict[str, Any] = {
            "stage": stage,
            "duration_ms": round(float(duration_ms), 2),
            "status": status,
        }
        if attributes:
            entry["attributes"] = dict(attributes)
        self._spans.append(entry)

    def to_summary(self) -> list[dict[str, Any]]:
        """Return ordered trace spans for API responses and the Adjuster Console."""
        return list(self._spans)
