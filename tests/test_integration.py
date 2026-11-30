"""Against real PostgreSQL and Kafka. Skipped unless CI (or you) point at them:

    QAECHI_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres
    QAECHI_TEST_KAFKA_BOOTSTRAP=localhost:9092
"""

import json
import os
import time
import uuid

import pytest

from qaechi.parser import config, jobqueue, store, worker
from qaechi.parser.schemas import JobRequest

DB = os.getenv("QAECHI_TEST_DATABASE_URL")
KAFKA = os.getenv("QAECHI_TEST_KAFKA_BOOTSTRAP")


@pytest.fixture
def pg():
    if not DB:
        pytest.skip("QAECHI_TEST_DATABASE_URL not set")
    from qaechi.parser.pgstore import PostgresStore

    s = PostgresStore(DB, pool_size=2)
    store.set_store(s)
    yield s
    s.close()


def req(doc: str) -> JobRequest:
    return JobRequest(document_id=doc, source="ledger.csv", doc_type="ledger")


def test_postgres_store_jobs_claims_and_results(pg, monkeypatch, ledger_csv):
    monkeypatch.setenv("QAECHI_SOURCE_DIR", str(ledger_csv.parent))
    job_id = str(uuid.uuid4())
    assert pg.insert_job(job_id, req("d")).status == "queued"
    assert pg.insert_job(job_id, req("d")).job_id == job_id  # idempotent
    assert pg.claim(job_id, 2) == "run"
    assert pg.claim(job_id, 2) == "run"
    assert pg.claim(job_id, 2) == "gave_up"
    assert pg.get_job(job_id).status == "failed"
    assert pg.claim(job_id, 2) == "done"

    from qaechi.parser.pipeline import run_job

    other = str(uuid.uuid4())
    doc = f"doc-{other}"
    pg.insert_job(other, req(doc))
    result = run_job(other, req(doc))
    job = pg.get_job(other)
    assert job.status == "succeeded" and job.result_id == result.id
    assert pg.get_result(result.id) == result
    items, total = pg.list_results(document_id=doc, limit=10, offset=0)
    assert total == 1 and items[0].id == result.id


def _consume_one() -> list[str]:
    """Run the real consumer loop until it has handled one message."""
    handled: list[str] = []
    real = worker.handle

    def counting(*args, **kwargs):
        outcome = real(*args, **kwargs)
        handled.append(outcome)
        return outcome

    worker.handle = counting
    try:
        deadline = time.monotonic() + 60
        worker.consume(lambda: bool(handled) or time.monotonic() > deadline)
    finally:
        worker.handle = real
    return handled


def test_kafka_round_trip_through_a_worker(pg, monkeypatch, ledger_csv):
    if not KAFKA:
        pytest.skip("QAECHI_TEST_KAFKA_BOOTSTRAP not set")
    from confluent_kafka import Consumer

    run = uuid.uuid4().hex[:8]
    monkeypatch.setenv("QAECHI_SOURCE_DIR", str(ledger_csv.parent))
    monkeypatch.setenv("QAECHI_KAFKA_BOOTSTRAP_SERVERS", KAFKA)
    monkeypatch.setenv("QAECHI_KAFKA_TOPIC_JOBS", f"t-jobs-{run}")
    monkeypatch.setenv("QAECHI_KAFKA_TOPIC_RESULTS", f"t-results-{run}")
    monkeypatch.setenv("QAECHI_KAFKA_GROUP_ID", f"g-{run}")

    job_id, doc = str(uuid.uuid4()), f"doc-{run}"
    pg.insert_job(job_id, req(doc))
    jobqueue.submit(job_id, req(doc))
    assert _consume_one() == ["processed"]
    assert pg.get_job(job_id).status == "succeeded"

    results = Consumer({"bootstrap.servers": KAFKA, "group.id": f"r-{run}",
                        "auto.offset.reset": "earliest"})
    results.subscribe([config.kafka_topic_results()])
    event = None
    end = time.monotonic() + 30
    while event is None and time.monotonic() < end:
        msg = results.poll(1.0)
        if msg is not None and not msg.error():
            event = json.loads(msg.value())
    results.close()
    assert event and event["jobId"] == job_id and event["status"] == "succeeded"

    # The same job delivered again is skipped, and its offset is still committed.
    jobqueue.submit(job_id, req(doc))
    assert _consume_one() == ["duplicate"]
