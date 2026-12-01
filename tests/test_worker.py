# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Queue mode: message format, worker decisions, and the API publishing instead of running."""

import json

import pytest
from fastapi.testclient import TestClient

from qaechi.parser import cli, config, jobqueue, store, worker
from qaechi.parser.api import create_app
from qaechi.parser.schemas import JobRequest

AUTH = {"X-Internal-Token": "test-token"}


def ledger_request(**extra) -> JobRequest:
    return JobRequest(document_id="doc-1", source="ledger.csv", doc_type="ledger", **extra)


class Outbox:
    """Stands in for Kafka: records what the worker publishes."""

    def __init__(self):
        self.sent = []

    def __call__(self, topic, key, value, headers):
        self.sent.append((topic, key, value, headers))

    def on(self, topic):
        return [json.loads(v) for t, _k, v, _h in self.sent if t == topic]


def test_job_message_round_trip():
    req = ledger_request(fields=[{"name": "total", "kind": "number"}])
    job_id, back = jobqueue.decode_job(jobqueue.encode_job("j-1", req))
    assert job_id == "j-1"
    assert back == req
    body = json.loads(jobqueue.encode_job("j-1", req))
    assert body["specVersion"] == "1"
    assert body["request"]["documentId"] == "doc-1"  # camelCase on the wire


@pytest.mark.parametrize("value, reason", [
    (b"", "empty"),
    (b"{not json", "not JSON"),
    (b"[1]", "not a JSON object"),
    (b'{"specVersion":"9","jobId":"x","request":{}}', "specVersion"),
    (b'{"specVersion":"1","request":{}}', "jobId"),
    (b'{"specVersion":"1","jobId":"x","request":{"documentId":""}}', "invalid request"),
])
def test_unreadable_messages_are_rejected(value, reason):
    with pytest.raises(ValueError, match=reason):
        jobqueue.decode_job(value)


def test_worker_runs_a_job_and_publishes_the_result(monkeypatch, ledger_csv):
    monkeypatch.setenv("QAECHI_SOURCE_DIR", str(ledger_csv.parent))
    db, out = store.get_store(), Outbox()
    value = jobqueue.encode_job("j-1", ledger_request())

    assert worker.handle(value, [], store=db, send=out) == "processed"

    job = db.get_job("j-1")  # created by the worker: the message did not come through the API
    assert job.status == "succeeded" and job.attempts == 1
    [event] = out.on(config.kafka_topic_results())
    assert event["status"] == "succeeded"
    assert event["resultId"] == job.result_id
    assert event["route"] == "parser"
    assert db.get_result(job.result_id).document_id == "doc-1"


def test_redelivery_of_a_finished_job_is_skipped(monkeypatch, ledger_csv):
    monkeypatch.setenv("QAECHI_SOURCE_DIR", str(ledger_csv.parent))
    db, out = store.get_store(), Outbox()
    value = jobqueue.encode_job("j-1", ledger_request())
    worker.handle(value, [], store=db, send=out)

    assert worker.handle(value, [], store=db, send=out) == "duplicate"
    assert len(out.on(config.kafka_topic_results())) == 1
    assert db.get_job("j-1").attempts == 1


def test_unreadable_message_goes_to_the_dlq_with_a_reason():
    out = Outbox()
    outcome = worker.handle(b"{oops", [("traceparent", b"00-x")], store=store.get_store(),
                            send=out)
    assert outcome == "dlq"
    [(topic, _key, value, headers)] = out.sent
    assert topic == config.kafka_topic_dlq()
    assert value == b"{oops"
    assert dict(headers)["qaechi-error"].startswith(b"not JSON")
    assert dict(headers)["traceparent"] == b"00-x"


def test_a_job_that_keeps_crashing_is_given_up(monkeypatch):
    monkeypatch.setenv("QAECHI_WORKER_MAX_ATTEMPTS", "2")
    db, out = store.get_store(), Outbox()
    req = ledger_request()
    db.insert_job("j-1", req)
    db.claim("j-1", 2)
    db.claim("j-1", 2)  # two deliveries that died mid-job

    assert worker.handle(jobqueue.encode_job("j-1", req), [], store=db, send=out) == "gave_up"
    job = db.get_job("j-1")
    assert job.status == "failed" and "gave up after 2" in job.error
    [event] = out.on(config.kafka_topic_results())
    assert event["status"] == "failed"


def test_api_in_queue_mode_publishes_instead_of_running(monkeypatch):
    monkeypatch.setenv("QAECHI_QUEUE", "kafka")
    sent = []
    monkeypatch.setattr(jobqueue, "submit",
                        lambda job_id, req, carrier=None: sent.append((job_id, req)))
    c = TestClient(create_app())
    resp = c.post("/jobs", headers=AUTH, json={"documentId": "d", "source": "ledger.csv",
                                               "docType": "ledger"})
    assert resp.status_code == 202
    job_id = resp.json()["jobId"]
    assert sent[0][0] == job_id
    assert c.get(f"/jobs/{job_id}", headers=AUTH).json()["status"] == "queued"
    assert c.get("/health").json()["queue"] == "kafka"


def test_api_reports_503_when_the_queue_is_down(monkeypatch):
    monkeypatch.setenv("QAECHI_QUEUE", "kafka")

    def down(*_args, **_kwargs):
        raise jobqueue.QueueError("no brokers")

    monkeypatch.setattr(jobqueue, "submit", down)
    c = TestClient(create_app())
    resp = c.post("/jobs", headers=AUTH, json={"documentId": "d", "source": "x.csv",
                                               "docType": "ledger"})
    assert resp.status_code == 503
    [job] = store.get_store()._jobs.values()
    assert job.status == "failed" and "not queued" in job.error


def test_kafka_conf_maps_env_to_librdkafka_keys(monkeypatch):
    monkeypatch.setenv("QAECHI_KAFKA_CONF_SECURITY_PROTOCOL", "SASL_SSL")
    monkeypatch.setenv("QAECHI_KAFKA_CONF_SASL_MECHANISM", "SCRAM-SHA-512")
    assert config.kafka_conf() == {"security.protocol": "SASL_SSL",
                                   "sasl.mechanism": "SCRAM-SHA-512"}


def test_worker_command_explains_missing_bootstrap(capsys):
    assert cli.main(["worker"]) == 2
    assert "QAECHI_KAFKA_BOOTSTRAP_SERVERS" in capsys.readouterr().err


@pytest.mark.parametrize("url, backend", [
    ("postgresql://u:p@h/db", "pgstore"),
    ("mysql://u:p@h/db", "mysqlstore"),
    ("mongodb+srv://u:p@cluster.example/db", "mongostore"),
])
def test_store_is_chosen_by_url_scheme(monkeypatch, url, backend):
    import importlib

    module = importlib.import_module(f"qaechi.parser.{backend}")
    cls = {"pgstore": "PostgresStore", "mysqlstore": "MySQLStore", "mongostore": "MongoStore"}
    monkeypatch.setattr(module, cls[backend], lambda u, pool_size: (backend, u))
    assert store.open_store(url) == (backend, url)


def test_unknown_database_scheme_is_explained():
    with pytest.raises(ValueError, match="unsupported scheme sqlite"):
        store.open_store("sqlite:///x.db")


def test_mysql_url_maps_to_connect_arguments():
    from qaechi.parser.mysqlstore import connect_args

    args = connect_args("mysql://app:p%40ss@db.example:3307/qaechi?ssl=true")
    assert args["host"] == "db.example" and args["port"] == 3307
    assert args["user"] == "app" and args["password"] == "p@ss"
    assert args["database"] == "qaechi" and args["ssl_verify_identity"] is True
