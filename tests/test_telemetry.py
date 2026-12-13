# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

import pytest

pytest.importorskip("opentelemetry.sdk")

from opentelemetry.sdk.metrics import MeterProvider  # noqa: E402
from opentelemetry.sdk.metrics.export import InMemoryMetricReader  # noqa: E402
from opentelemetry.sdk.trace import TracerProvider  # noqa: E402
from opentelemetry.sdk.trace.export import SimpleSpanProcessor  # noqa: E402
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,  # noqa: E402
)

from qaechi.parser import parse, telemetry  # noqa: E402


@pytest.fixture
def otel():
    telemetry.reset_for_tests()
    reader = InMemoryMetricReader()
    spans = InMemorySpanExporter()
    tp = TracerProvider()
    tp.add_span_processor(SimpleSpanProcessor(spans))
    telemetry._install(tp.get_tracer("test"), MeterProvider(metric_readers=[reader]).get_meter("test"))
    yield reader, spans
    telemetry.reset_for_tests()


def points(reader, name):
    data = reader.get_metrics_data()
    out = []
    for rm in data.resource_metrics:
        for sm in rm.scope_metrics:
            for m in sm.metrics:
                if m.name == name:
                    out.extend(m.data.data_points)
    return out


def test_parser_route_records_job_steps_and_quality(otel, ledger_csv):
    reader, spans = otel
    parse(str(ledger_csv), "ledger", lines=True)

    names = [s.name for s in spans.get_finished_spans()]
    assert "qaechi.job" in names
    assert {"qaechi.step.fetch", "qaechi.step.parse", "qaechi.step.save"} <= set(names)
    job = next(s for s in spans.get_finished_spans() if s.name == "qaechi.job")
    step = next(s for s in spans.get_finished_spans() if s.name == "qaechi.step.parse")
    assert step.parent.span_id == job.context.span_id

    jobs = points(reader, "qaechi.jobs")
    assert [(p.attributes["route"], p.attributes["status"], p.value) for p in jobs] == \
        [("parser", "succeeded", 1)]

    values = {p.attributes["evidence"]: p.value for p in points(reader, "qaechi.values")}
    assert values == {"verified": 4}  # three lines and the total, each with a quote

    steps = {p.attributes["step"] for p in points(reader, "qaechi.step.duration")}
    assert {"fetch", "parse", "save"} <= steps

    results = [(p.attributes["groundedness"], p.value) for p in points(reader, "qaechi.results")]
    assert results == [("yes", 1)]


def test_failed_job_is_counted(otel, tmp_path):
    reader, _ = otel
    bad = tmp_path / "ledger.csv"
    bad.write_text("no,header,here\n1,2,3\n", encoding="utf-8")
    with pytest.raises(Exception):
        parse(str(bad), "ledger", lines=True)
    statuses = [(p.attributes["status"], p.value) for p in points(reader, "qaechi.jobs")]
    assert statuses == [("failed", 1)]


def test_off_by_default_is_a_no_op(monkeypatch, ledger_csv):
    for key in ("OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT",
                "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "QAECHI_OTEL"):
        monkeypatch.delenv(key, raising=False)
    telemetry.reset_for_tests()
    assert parse(str(ledger_csv), "ledger", lines=True).route == "parser"
    assert telemetry._m == {}


def test_model_calls_record_tokens_and_time(otel, monkeypatch):
    from pydantic import BaseModel

    from qaechi.parser import llm, providers

    class Answer(BaseModel):
        n: int

    class Provider:
        name = "ollama"

        def model(self):
            return "gemma4:e4b"

        def structured(self, schema, messages):
            providers.report_usage(900, 40)
            return schema(n=1)

    class Broken(Provider):
        def structured(self, schema, messages):
            providers.report_usage(500)
            raise RuntimeError("cut")

    reader, _ = otel
    monkeypatch.setattr(llm, "provider", lambda role="extract": Provider())
    llm.structured(Answer, "s", "u")
    monkeypatch.setattr(llm, "provider", lambda role="extract": Broken())
    with pytest.raises(RuntimeError):
        llm.structured(Answer, "s", "u")

    tokens = {(p.attributes["type"], p.value) for p in points(reader, "qaechi.llm.tokens")}
    assert tokens == {("input", 1400), ("output", 40)}  # a failed call's tokens still count
    (timed,) = points(reader, "qaechi.llm.call.duration")
    assert timed.count == 1  # only the call that succeeded
    assert dict(timed.attributes) == {"call": "chat", "provider": "ollama", "model": "gemma4:e4b"}
