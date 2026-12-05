# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""JSON logs, log levels, the worker's health port, and no document content in logs."""

import io
import json
import logging
import urllib.error
import urllib.request

import pytest

from qaechi.parser import __version__, config, health, jobqueue, logs, store, worker
from qaechi.parser.schemas import JobRequest


@pytest.fixture
def json_lines(monkeypatch):
    """Everything logged at DEBUG and above, formatted as JSON. Yields lines() -> parsed lines."""
    monkeypatch.setenv("QAECHI_LOG_FORMAT", "json")
    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    handler.setFormatter(logs.JsonFormatter())
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    yield lambda: [json.loads(line) for line in buf.getvalue().splitlines()]
    root.removeHandler(handler)
    root.setLevel(old_level)


def test_json_line_has_ecs_fields_and_context(json_lines):
    with logs.context(job_id="j-1", run_id="nightly", document_id="doc-1"):
        logging.getLogger("qaechi.parser.test").info("job %s done", "j-1",
                                                     extra=logs.fields(outcome="processed"))
    [line] = json_lines()
    assert line["message"] == "job j-1 done"
    assert line["log.level"] == "info"
    assert line["log.logger"] == "qaechi.parser.test"
    assert line["service.name"] == "qaechi-parser"
    assert line["service.version"] == __version__
    assert line["job.id"] == "j-1" and line["run.id"] == "nightly" and line["document.id"] == "doc-1"
    assert line["outcome"] == "processed"
    assert line["@timestamp"].endswith("Z")
    assert "trace.id" not in line  # no span is active


def test_context_ends_with_the_block(json_lines):
    log = logging.getLogger("qaechi.parser.test")
    with logs.context(job_id="j-1"):
        with logs.context(document_id="doc-1"):
            log.info("inner")
        log.info("outer")
    log.info("after")
    inner, outer, after = json_lines()
    assert inner["job.id"] == "j-1" and inner["document.id"] == "doc-1"
    assert outer["job.id"] == "j-1" and "document.id" not in outer
    assert "job.id" not in after


def test_exceptions_have_error_fields(json_lines):
    try:
        raise ValueError("bad input")
    except ValueError:
        logging.getLogger("qaechi.parser.test").exception("failed")
    [line] = json_lines()
    assert line["error.type"] == "ValueError"
    assert line["error.message"] == "bad input"
    assert "Traceback" in line["error.stack_trace"]


def test_trace_ids_come_from_the_current_span(json_lines):
    pytest.importorskip("opentelemetry.sdk")
    from opentelemetry.sdk.trace import TracerProvider

    tracer = TracerProvider().get_tracer("test")
    with tracer.start_as_current_span("job") as span:
        logging.getLogger("qaechi.parser.test").info("inside")
        ctx = span.get_span_context()
    [line] = json_lines()
    assert line["trace.id"] == format(ctx.trace_id, "032x")
    assert line["span.id"] == format(ctx.span_id, "016x")


@pytest.mark.parametrize("value, expected", [
    (None, logging.WARNING), ("debug", logging.DEBUG), ("INFO", logging.INFO),
    ("warn", logging.WARNING), ("error", logging.ERROR), ("loud", logging.WARNING),
])
def test_log_level_from_the_environment(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("QAECHI_LOG_LEVEL", raising=False)
    else:
        monkeypatch.setenv("QAECHI_LOG_LEVEL", value)
    assert logs.log_level(logging.WARNING) == expected


def test_setup_replaces_only_its_own_handler(monkeypatch):
    root = logging.getLogger()
    other = logging.NullHandler()
    root.addHandler(other)
    old_level = root.level
    try:
        monkeypatch.setenv("QAECHI_LOG_FORMAT", "json")
        assert logs.setup(logging.INFO) == "json"
        monkeypatch.setenv("QAECHI_LOG_FORMAT", "text")
        assert logs.setup(logging.INFO) == "text"
        ours = [h for h in root.handlers if h.get_name() == "qaechi"]
        assert len(ours) == 1 and not isinstance(ours[0].formatter, logs.JsonFormatter)
        assert other in root.handlers
    finally:
        for h in [h for h in root.handlers if h.get_name() == "qaechi"]:
            root.removeHandler(h)
        root.removeHandler(other)
        root.setLevel(old_level)


def test_uvicorn_keeps_its_own_output_unless_json(monkeypatch):
    monkeypatch.delenv("QAECHI_LOG_FORMAT", raising=False)
    assert logs.uvicorn_options() == {}
    monkeypatch.setenv("QAECHI_LOG_FORMAT", "json")
    assert logs.uvicorn_options() == {"log_config": None, "log_level": "info"}


def test_a_whole_job_logs_ids_but_no_document_content(monkeypatch, ledger_csv, json_lines):
    monkeypatch.setenv("QAECHI_SOURCE_DIR", str(ledger_csv.parent))
    req = JobRequest(document_id="doc-1", source="ledger.csv", doc_type="ledger",
                     fields=[{"name": "total", "kind": "number"}])
    sent = []
    outcome = worker.handle(jobqueue.encode_job("j-1", req, run_id="nightly"), [],
                            store=store.get_store(), send=lambda *a: sent.append(a))
    assert outcome == "processed"

    lines = json_lines()
    job_lines = [line for line in lines if line.get("job.id") == "j-1"]
    assert job_lines, lines
    assert all(line["run.id"] == "nightly" and line["document.id"] == "doc-1" for line in job_lines)
    text = "\n".join(json.dumps(line, ensure_ascii=False) for line in lines)
    for content in ("Monthly statement", "Design work", "Hosting", "1,200,000", "1225000", "30000"):
        assert content not in text


def test_health_check_needs_every_process_alive_and_consuming():
    assert worker.health_check([1, 1], lambda: 2) == (True, {"processes": 2, "alive": 2, "consuming": 2})
    assert worker.health_check([1, 0], lambda: 2)[0] is False  # one is still starting
    assert worker.health_check([1, 1], lambda: 1)[0] is False  # one has stopped


def test_health_endpoint_answers_200_or_503():
    state = {"ok": False}
    server = health.serve(0, lambda: (state["ok"], {"processes": 1}), host="127.0.0.1")
    url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(f"{url}/health", timeout=5)
        assert err.value.code == 503
        assert json.loads(err.value.read()) == {"status": "unavailable", "processes": 1}

        state["ok"] = True
        with urllib.request.urlopen(f"{url}/health", timeout=5) as resp:
            assert resp.status == 200
            assert json.loads(resp.read())["status"] == "ok"

        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(f"{url}/other", timeout=5)
        assert err.value.code == 404
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("value, expected", [(None, None), ("8081", 8081), ("0", None), ("99999", None),
                                             ("x", None)])
def test_health_port_setting(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("QAECHI_HEALTH_PORT", raising=False)
    else:
        monkeypatch.setenv("QAECHI_HEALTH_PORT", value)
    assert config.health_port() == expected


def test_single_process_worker_serves_health(monkeypatch):
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    monkeypatch.setenv("QAECHI_HEALTH_PORT", str(port))
    monkeypatch.setenv("QAECHI_HEALTH_HOST", "127.0.0.1")
    monkeypatch.setattr(worker.signal, "signal", lambda *_a: None)
    seen = []

    def fake_consume(stop, on_ready=None):
        for _ in range(2):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
                    seen.append(resp.status)
            except urllib.error.HTTPError as err:
                seen.append(err.code)
            on_ready()

    monkeypatch.setattr(worker, "consume", fake_consume)
    root = logging.getLogger()
    level = root.level
    try:
        assert worker.run(1) == 0
    finally:
        for h in [h for h in root.handlers if h.get_name() == "qaechi"]:
            root.removeHandler(h)
        root.setLevel(level)
    assert seen == [503, 200]  # not ready until the consumer has subscribed
