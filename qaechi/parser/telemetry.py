# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""OpenTelemetry metrics and traces for jobs, pipeline steps and extraction quality.

Off unless both are true:
  - the `otel` extra is installed: pip install "qaechi-parser[otel]"
  - an OTLP endpoint is configured: OTEL_EXPORTER_OTLP_ENDPOINT (or the per-signal
    OTEL_EXPORTER_OTLP_METRICS_ENDPOINT / OTEL_EXPORTER_OTLP_TRACES_ENDPOINT),
    or QAECHI_OTEL=on to use the SDK defaults.

Everything here is safe to call when telemetry is off: the functions do nothing.

Metrics (Prometheus names after OTLP ingestion):
  qaechi_jobs_total{route,doc_type,status}
  qaechi_job_duration_seconds{route,doc_type,status}       histogram
  qaechi_step_duration_seconds{step,route}                 histogram
  qaechi_values_total{route,doc_type,evidence}             evidence = verified | unverified | missing
  qaechi_quotes_not_in_source_total{route,doc_type}
  qaechi_results_total{route,doc_type,groundedness}
  qaechi_queue_messages_total{outcome}                     worker: processed | duplicate | dlq | gave_up
  qaechi_cache_lookups_total{outcome}                      result cache: hit | miss | error
  qaechi_llm_throttled_total{call,reason}                  call = chat | embed; reason = limit | 429
  qaechi_llm_throttle_wait_seconds{call,reason}            histogram of time spent waiting

Queue mode carries the W3C `traceparent` in Kafka headers, so one trace covers the HTTP
request, the queue and the worker.
"""

from __future__ import annotations

import contextlib
import logging
import os
import threading
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .schemas import Extraction

log = logging.getLogger(__name__)

_lock = threading.Lock()
_ready = False
_tracer: Any = None
_m: dict[str, Any] = {}


def _wanted() -> bool:
    if (os.getenv("QAECHI_OTEL") or "").strip().lower() in ("0", "off", "false", "no"):
        return False
    if (os.getenv("QAECHI_OTEL") or "").strip().lower() in ("1", "on", "true", "yes"):
        return True
    return any(os.getenv(k) for k in ("OTEL_EXPORTER_OTLP_ENDPOINT",
                                      "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT",
                                      "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"))


def setup() -> bool:
    """Configure the SDK once. Returns True when telemetry is on."""
    global _ready, _tracer
    if _ready:
        return bool(_m)
    with _lock:
        if _ready:
            return bool(_m)
        _ready = True
        if not _wanted():
            return False
        try:
            from opentelemetry import metrics, trace
            from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.metrics import MeterProvider
            from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor
        except ImportError:
            log.warning("telemetry requested but the otel extra is missing: "
                        "pip install 'qaechi-parser[otel]'")
            return False

        from . import __version__

        resource = Resource.create({"service.name": os.getenv("OTEL_SERVICE_NAME", "qaechi-parser"),
                                    "service.version": __version__})
        tp = TracerProvider(resource=resource)
        tp.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        trace.set_tracer_provider(tp)
        mp = MeterProvider(resource=resource,
                           metric_readers=[PeriodicExportingMetricReader(OTLPMetricExporter())])
        metrics.set_meter_provider(mp)
        _install(trace.get_tracer("qaechi.parser", __version__),
                 metrics.get_meter("qaechi.parser", __version__))
        log.info("telemetry on: OTLP export for metrics and traces")
        return True


def _install(tracer: Any, meter: Any) -> None:
    """Create the instruments. Separate from setup() so tests can pass in-memory providers."""
    global _tracer
    _tracer = tracer
    _m.update({
        "jobs": meter.create_counter("qaechi.jobs", unit="{job}",
                                     description="Finished jobs by route and status"),
        "job_duration": meter.create_histogram("qaechi.job.duration", unit="s",
                                               description="Job wall time"),
        "step_duration": meter.create_histogram("qaechi.step.duration", unit="s",
                                                description="Pipeline step wall time"),
        "values": meter.create_counter("qaechi.values", unit="{value}",
                                       description="Extracted values by evidence state"),
        "not_in_source": meter.create_counter("qaechi.quotes.not_in_source", unit="{quote}",
                                              description="Quotes the model gave that are not in the source"),
        "results": meter.create_counter("qaechi.results", unit="{result}",
                                        description="Results by groundedness"),
        "messages": meter.create_counter("qaechi.queue.messages", unit="{message}",
                                         description="Queue messages handled by workers"),
        "cache": meter.create_counter("qaechi.cache.lookups", unit="{lookup}",
                                      description="Result cache lookups by outcome"),
        "throttled": meter.create_counter("qaechi.llm.throttled", unit="{call}",
                                          description="Model calls delayed by the rate limit or a 429"),
        "throttle_wait": meter.create_histogram("qaechi.llm.throttle.wait", unit="s",
                                                description="Time a model call waited before it ran"),
        "llm_tokens": meter.create_counter("qaechi.llm.tokens", unit="{token}",
                                           description="Tokens the model server counted, input and output"),
        "llm_call": meter.create_histogram("qaechi.llm.call.duration", unit="s",
                                           description="Time of a model call that succeeded, without waits"),
        "hidden": meter.create_counter("qaechi.security.hidden", unit="{char}",
                                       description="Characters no one can see, by reason"),
        "instructions": meter.create_counter("qaechi.security.instructions", unit="{page}",
                                             description="Pages with instruction-like text"),
        "masked": meter.create_counter("qaechi.security.masked", unit="{value}",
                                       description="ID numbers covered, by kind and stage"),
    })


def reset_for_tests() -> None:
    global _ready, _tracer
    with _lock:
        _ready = True  # do not configure the global SDK during tests
        _tracer = None
        _m.clear()


@contextlib.contextmanager
def span(name: str, **attrs: Any) -> Iterator[None]:
    if _tracer is None:
        yield
        return
    clean = {k: v for k, v in attrs.items() if v is not None}
    with _tracer.start_as_current_span(name, attributes=clean):
        yield


def record_step(step: str, route: str | None, seconds: float) -> None:
    if _m:
        _m["step_duration"].record(seconds, {"step": step, "route": route or "pending"})


def record_job(route: str | None, doc_type: str, status: str, seconds: float) -> None:
    if not _m:
        return
    attrs = {"route": route or "unknown", "doc_type": doc_type, "status": status}
    _m["jobs"].add(1, attrs)
    _m["job_duration"].record(seconds, attrs)


def record_result(result: Extraction) -> None:
    """Quality metrics: how many values came back with evidence, without it, or empty."""
    if not _m:
        return
    base = {"route": result.route, "doc_type": result.doc_type}
    missing_quotes = set(result.quote_check.not_in_source)
    counts = {"verified": 0, "unverified": 0, "missing": 0}

    def tally(where: str, fv: Any) -> None:
        if fv is None or fv.value is None:
            counts["missing"] += 1
        elif fv.provenance is None or where in missing_quotes:
            counts["unverified"] += 1
        else:
            counts["verified"] += 1

    for name, fv in result.fields.items():
        tally(f"fields.{name}", fv)
    for i, line in enumerate(result.lines):
        tally(f"lines[{i}].amount", line.amount)
    if result.total is not None:
        tally("total", result.total)

    for evidence, n in counts.items():
        if n:
            _m["values"].add(n, {**base, "evidence": evidence})
    if missing_quotes:
        _m["not_in_source"].add(len(missing_quotes), base)
    _m["results"].add(1, {**base, "groundedness": result.groundedness})


def record_security(hidden: Any, instruction_pages: dict[int, int]) -> None:
    """Hidden text by reason (characters) and pages with instruction-like text. Counts only:
    no text, values or document ids."""
    if not _m:
        return
    for h in hidden:
        _m["hidden"].add(h.chars, {"reason": h.reason})
    if instruction_pages:
        _m["instructions"].add(len(instruction_pages))


def record_masked(counts: dict[str, int], stage: str = "model") -> None:
    """Distinct ID numbers covered in one document, by kind."""
    if _m:
        for kind, n in counts.items():
            _m["masked"].add(n, {"kind": kind, "stage": stage})


def record_message(outcome: str) -> None:
    if _m:
        _m["messages"].add(1, {"outcome": outcome})


def record_cache(outcome: str) -> None:
    if _m:
        _m["cache"].add(1, {"outcome": outcome})


def record_throttle(call: str, reason: str, seconds: float) -> None:
    """A model call that had to wait: `limit` for the configured RPM/TPM, `429` for the provider."""
    if not _m:
        return
    attrs = {"call": call, "reason": reason}
    _m["throttled"].add(1, attrs)
    _m["throttle_wait"].record(seconds, attrs)


def record_llm_call(call: str, provider: str, model: str, seconds: float | None,
                    input_tokens: int, output_tokens: int) -> None:
    """One model call. `seconds` is None for a call that failed; its tokens still count."""
    if not _m:
        return
    attrs = {"call": call, "provider": provider, "model": model}
    if input_tokens:
        _m["llm_tokens"].add(input_tokens, {**attrs, "type": "input"})
    if output_tokens:
        _m["llm_tokens"].add(output_tokens, {**attrs, "type": "output"})
    if seconds is not None:
        _m["llm_call"].record(seconds, attrs)


def inject() -> dict[str, str]:
    """The current trace context as W3C headers, for a message about to be published."""
    if _tracer is None:
        return {}
    from opentelemetry.propagate import inject as _inject

    carrier: dict[str, str] = {}
    _inject(carrier)
    return carrier


@contextlib.contextmanager
def remote_parent(carrier: dict[str, str]) -> Iterator[None]:
    """Continue the trace that published a message, so the worker's spans join it."""
    if _tracer is None or not carrier:
        yield
        return
    from opentelemetry import context
    from opentelemetry.propagate import extract

    token = context.attach(extract(carrier))
    try:
        yield
    finally:
        context.detach(token)
