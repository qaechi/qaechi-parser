# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""errorCode on failed jobs and runId in result events (contracts 1.1)."""

import json

import pytest

from qaechi.parser import config, errors, jobqueue, store, worker
from qaechi.parser.errors import ERROR_CODES, error_code
from qaechi.parser.llm import InputTooLarge
from qaechi.parser.pipeline.graph import JobTimeout
from qaechi.parser.ratelimit import RateLimitExceeded
from qaechi.parser.registry import LayoutError
from qaechi.parser.schemas import JobRequest
from qaechi.parser.sources import SourceError


class Outbox:
    def __init__(self):
        self.sent = []

    def __call__(self, topic, key, value, headers):
        self.sent.append((topic, value))

    def results(self):
        return [json.loads(v) for t, v in self.sent if t == config.kafka_topic_results()]


def request(source="ledger.csv", **extra) -> JobRequest:
    return JobRequest(document_id="doc-1", source=source, doc_type="ledger", **extra)


class RateLimitError(Exception):  # the name the model SDKs use for HTTP 429
    pass


@pytest.mark.parametrize("exc, code", [
    (SourceError("source not found: a.pdf", "source_not_found"), "source_not_found"),
    (SourceError("could not read source a.pdf: SlowDown"), "upstream_error"),
    (InputTooLarge("too long"), "source_too_large"),
    (LayoutError("no amount column"), "unsupported_format"),
    (errors.UnsupportedFormat("unsupported format: .xyz"), "unsupported_format"),
    (errors.InvalidRequest("nothing to extract"), "invalid_request"),
    (JobTimeout("job exceeded 1800s"), "timeout"),
    (RateLimitExceeded("waited too long"), "rate_limited"),
    (RateLimitError("429"), "rate_limited"),
    (KeyError("bug"), "internal"),
])
def test_codes(exc, code):
    assert error_code(exc) == code
    assert code in ERROR_CODES


def test_code_of_a_wrapped_upstream_error():
    import httpx

    try:
        try:
            raise httpx.ConnectError("refused")
        except httpx.ConnectError as inner:
            raise RuntimeError("extract failed") from inner
    except RuntimeError as exc:
        assert error_code(exc) == "upstream_error"


def test_failed_job_has_a_code_in_its_status_and_result_event(monkeypatch, tmp_path):
    monkeypatch.setenv("QAECHI_SOURCE_DIR", str(tmp_path))
    db, out = store.get_store(), Outbox()

    worker.handle(jobqueue.encode_job("j-1", request("missing.csv")), [], store=db, send=out)

    job = db.get_job("j-1")
    assert job.status == "failed" and job.error_code == "source_not_found"
    [event] = out.results()
    assert event["errorCode"] == "source_not_found"
    assert event["runId"] is None


def test_succeeded_job_has_no_code(monkeypatch, ledger_csv):
    monkeypatch.setenv("QAECHI_SOURCE_DIR", str(ledger_csv.parent))
    db, out = store.get_store(), Outbox()
    worker.handle(jobqueue.encode_job("j-1", request()), [], store=db, send=out)
    assert db.get_job("j-1").error_code is None
    assert out.results()[0]["errorCode"] is None


def test_run_id_comes_back_in_the_result_event(monkeypatch, ledger_csv):
    monkeypatch.setenv("QAECHI_SOURCE_DIR", str(ledger_csv.parent))
    db, out = store.get_store(), Outbox()
    value = jobqueue.encode_job("qb-r1-1-a1", request(), run_id="r1")
    assert json.loads(value)["runId"] == "r1"

    worker.handle(value, [], store=db, send=out)

    [event] = out.results()
    assert event["runId"] == "r1" and event["status"] == "succeeded"


def test_given_up_job_has_max_attempts(monkeypatch, tmp_path):
    monkeypatch.setenv("QAECHI_SOURCE_DIR", str(tmp_path))
    monkeypatch.setenv("QAECHI_WORKER_MAX_ATTEMPTS", "1")
    db, out = store.get_store(), Outbox()
    db.insert_job("j-1", request())
    db.claim("j-1", 1)  # a worker took it and died

    outcome = worker.handle(jobqueue.encode_job("j-1", request(), run_id="r1"), [],
                            store=db, send=out)

    assert outcome == "gave_up"
    assert db.get_job("j-1").error_code == "max_attempts"
    [event] = out.results()
    assert event["errorCode"] == "max_attempts" and event["runId"] == "r1"


@pytest.mark.parametrize("run_id", ["", 7, "x" * 201])
def test_invalid_run_id_is_rejected(run_id):
    body = {"specVersion": "1", "jobId": "j-1", "runId": run_id,
            "request": request().model_dump(mode="json", by_alias=True)}
    with pytest.raises(ValueError, match="runId"):
        jobqueue.decode_message(json.dumps(body).encode())


def test_unknown_envelope_fields_are_ignored():
    body = {"specVersion": "1", "jobId": "j-1", "runId": "r1", "somethingNew": True,
            "request": request().model_dump(mode="json", by_alias=True)}
    msg = jobqueue.decode_message(json.dumps(body).encode())
    assert (msg.job_id, msg.run_id) == ("j-1", "r1")


def test_job_status_shows_the_code():
    db = store.get_store()
    db.insert_job("j-1", request())
    db.update_job("j-1", "failed", error="boom", error_code="internal")
    assert db.get_job("j-1").model_dump(by_alias=True)["errorCode"] == "internal"
