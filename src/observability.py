"""Optional OpenTelemetry traces and metrics (ADR 0030).

Install ``provena-agent-memory[otel]`` and set ``OTEL_EXPORTER_OTLP_ENDPOINT`` to turn it on.
Without both, every helper here is a no-op, so the core package never depends on
OpenTelemetry.

Memory is sensitive, so telemetry never carries query text, claim values or event
payloads: spans hold IDs, methods, counts and timings, and URL query strings are removed
before a span is exported.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

try:  # the API package is small; the SDK and exporters are only needed to export
    from opentelemetry import metrics, propagate, trace
except ImportError:  # pragma: no cover - exercised when the extra is not installed
    metrics = propagate = trace = None  # type: ignore[assignment]

_configured = False
URL_ATTRIBUTES = ("http.target", "http.url", "url.full", "url.query")


def enabled(environ: Mapping[str, str] | None = None) -> bool:
    environ = os.environ if environ is None else environ
    if trace is None or not (environ.get("OTEL_EXPORTER_OTLP_ENDPOINT") or environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")):
        return False
    import importlib.util

    # The API can arrive through other packages; exporting needs the [otel] extra.
    required = ("opentelemetry.sdk", "opentelemetry.exporter.otlp.proto.http", "opentelemetry.instrumentation.fastapi")
    return all(importlib.util.find_spec(name) is not None for name in required)


def _strip_query(key: str, value: Any) -> Any:
    if not isinstance(value, str):
        return value
    if key == "url.query":
        return ""
    return value.split("?", 1)[0]


def scrub_processor() -> Any:
    """A span processor that removes URL query strings, which can hold memory text."""
    from opentelemetry.sdk.trace import SpanProcessor

    class ScrubQueryStrings(SpanProcessor):
        def on_start(self, span: Any, parent_context: Any = None) -> None:
            for key in URL_ATTRIBUTES:
                value = span.attributes.get(key) if span.attributes else None
                if value is not None:
                    span.set_attribute(key, _strip_query(key, value))

    return ScrubQueryStrings()


def configure(service_name: str, *, span_exporter: Any = None, metric_reader: Any = None) -> bool:
    """Install global tracer and meter providers once. Returns False when telemetry is off.

    Tests pass in-memory exporters; production uses OTLP over HTTP from the standard
    ``OTEL_*`` environment variables.
    """
    global _configured
    if _configured:
        return True
    if span_exporter is None and not enabled():
        return False
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor

    resource = Resource.create({"service.name": os.environ.get("OTEL_SERVICE_NAME", service_name)})
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(scrub_processor())
    if span_exporter is not None:
        tracer_provider.add_span_processor(SimpleSpanProcessor(span_exporter))
    else:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
            OTLPSpanExporter,
        )

        tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(tracer_provider)
    if metric_reader is None and span_exporter is None:
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import (
            OTLPMetricExporter,
        )
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader

        metric_reader = PeriodicExportingMetricReader(OTLPMetricExporter())
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[metric_reader] if metric_reader else []))
    _configured = True
    return True


def instrument_api(app: Any, engine: Any) -> None:
    """Trace every HTTP route and SQL statement of the API (statement text, never parameters)."""
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    def scrub_request(span: Any, scope: Any) -> None:
        # The ASGI middleware sets URL attributes again after the span starts, so the
        # processor's on_start is too early for them; this hook runs after it.
        if span is not None and span.is_recording():
            for key in URL_ATTRIBUTES:
                value = span.attributes.get(key) if span.attributes else None
                if value is not None:
                    span.set_attribute(key, _strip_query(key, value))

    FastAPIInstrumentor.instrument_app(app, excluded_urls="health,ready", server_request_hook=scrub_request)
    instrument_engine(engine)


def instrument_engine(engine: Any) -> None:
    """One client span per SQL statement on this engine.

    Done with SQLAlchemy events rather than SQLAlchemyInstrumentor, which is a process-wide
    singleton: it instruments only the first engine it is given, and importing provena.api
    already creates one app.
    """
    from sqlalchemy import event

    tracer = trace.get_tracer("provena.sql")

    @event.listens_for(engine, "before_cursor_execute")
    def start(conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, executemany: bool) -> None:
        current = tracer.start_span(
            statement.split(None, 1)[0].upper() if statement.strip() else "SQL",
            kind=trace.SpanKind.CLIENT,
            attributes={"db.system.name": "postgresql", "db.query.text": statement},
        )
        conn.info.setdefault("provena_spans", []).append(current)

    @event.listens_for(engine, "after_cursor_execute")
    def finish(conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, executemany: bool) -> None:
        spans = conn.info.get("provena_spans")
        if spans:
            spans.pop().end()

    @event.listens_for(engine, "handle_error")
    def failed(exception_context: Any) -> None:
        spans = exception_context.connection.info.get("provena_spans") if exception_context.connection is not None else None
        if spans:
            current = spans.pop()
            current.set_status(trace.Status(trace.StatusCode.ERROR, type(exception_context.original_exception).__name__))
            current.end()


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[Any]:
    if trace is None:
        yield None
        return
    with trace.get_tracer("provena").start_as_current_span(name, attributes={k: v for k, v in attributes.items() if v is not None}) as current:
        yield current


_instruments: dict[str, Any] = {}


def _instrument(kind: str, name: str, **kwargs: Any) -> Any:
    if name not in _instruments:
        meter = metrics.get_meter("provena")
        _instruments[name] = getattr(meter, kind)(name, **kwargs)
    return _instruments[name]


def record_retrieval(method: str, results: int, seconds: float) -> None:
    if metrics is None:
        return
    attributes = {"provena.retrieval.method": method}
    _instrument("create_histogram", "provena.retrieval.duration", unit="s", description="Agent retrieval time, by method").record(seconds, attributes)
    _instrument("create_histogram", "provena.retrieval.results", unit="{claim}", description="Claims returned per retrieval").record(results, attributes)


def record_redactions(kinds: Mapping[str, int]) -> None:
    if metrics is None or not kinds:
        return
    counter = _instrument("create_counter", "provena.redactions", unit="{value}", description="Secrets and personal data removed before storage, by kind")
    for kind, count in kinds.items():
        counter.add(count, {"provena.redaction.kind": kind})


def inject_headers(headers: dict[str, str]) -> dict[str, str]:
    """Add W3C trace context so the API continues the caller's trace."""
    if propagate is not None:
        propagate.inject(headers)
    return headers


class Timer:
    def __enter__(self) -> Timer:
        self.started = time.perf_counter()
        return self

    def __exit__(self, *exc: object) -> None:
        self.seconds = time.perf_counter() - self.started
