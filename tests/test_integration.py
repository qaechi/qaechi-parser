# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Against real databases and Kafka. Each part is skipped unless CI (or you) point at it:

    QAECHI_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres
    QAECHI_TEST_MYSQL_URL=mysql://root:mysql@127.0.0.1:3306/qaechi
    QAECHI_TEST_MONGODB_URL=mongodb://localhost:27017/qaechi
    QAECHI_TEST_KAFKA_BOOTSTRAP=localhost:9092
    QAECHI_TEST_REDIS_URL=redis://localhost:6379/0
"""

import json
import os
import time
import uuid

import pytest

from qaechi.parser import cache, config, jobqueue, ratelimit, redisconn, store, worker
from qaechi.parser.schemas import JobRequest

DB = os.getenv("QAECHI_TEST_DATABASE_URL")
KAFKA = os.getenv("QAECHI_TEST_KAFKA_BOOTSTRAP")
REDIS = os.getenv("QAECHI_TEST_REDIS_URL")
STORES = {
    "postgres": "QAECHI_TEST_DATABASE_URL",
    "mysql": "QAECHI_TEST_MYSQL_URL",
    "mongodb": "QAECHI_TEST_MONGODB_URL",
}


@pytest.fixture(params=sorted(STORES))
def db(request):
    url = os.getenv(STORES[request.param])
    if not url:
        pytest.skip(f"{STORES[request.param]} not set")
    s = store.open_store(url, pool_size=2)
    assert s.backend == request.param
    store.set_store(s)
    yield s
    s.close()


@pytest.fixture
def pg():
    if not DB:
        pytest.skip("QAECHI_TEST_DATABASE_URL not set")
    s = store.open_store(DB, pool_size=2)
    store.set_store(s)
    yield s
    s.close()


def req(doc: str) -> JobRequest:
    return JobRequest(document_id=doc, source="ledger.csv", doc_type="ledger")


def test_store_jobs_claims_and_results(db, monkeypatch, ledger_csv):
    monkeypatch.setenv("QAECHI_SOURCE_DIR", str(ledger_csv.parent))
    job_id = str(uuid.uuid4())
    assert db.insert_job(job_id, req("d")).status == "queued"
    assert db.insert_job(job_id, req("d")).job_id == job_id  # idempotent
    assert db.claim(job_id, 2) == "run"
    assert db.get_job(job_id).attempts == 1
    assert db.claim(job_id, 2) == "run"
    assert db.claim(job_id, 2) == "gave_up"
    job = db.get_job(job_id)
    assert job.status == "failed" and job.error == "gave up after 2 attempts"
    assert job.error_code == "max_attempts"
    assert job.finished_at is not None and job.finished_at.tzinfo is not None
    assert db.claim(job_id, 2) == "done"

    from qaechi.parser.pipeline import run_job

    other = str(uuid.uuid4())
    doc = f"doc-{other}"
    db.insert_job(other, req(doc))
    result = run_job(other, req(doc))
    job = db.get_job(other)
    assert job.status == "succeeded" and job.result_id == result.id
    assert db.get_result(result.id) == result
    db.save_result(result)  # saving the same result again changes nothing
    items, total = db.list_results(document_id=doc, limit=10, offset=0)
    assert total == 1 and items[0].id == result.id
    assert db.get_result("missing") is None and db.get_job("missing") is None

    # errorCode is stored, and cleared when the job runs again (2.6 column on existing tables too).
    third = str(uuid.uuid4())
    db.insert_job(third, req(f"doc-{third}"))
    db.update_job(third, "failed", error="source not found: x", error_code="source_not_found")
    assert db.get_job(third).error_code == "source_not_found"
    db.update_job(third, "running")
    assert db.get_job(third).error_code is None


def test_store_result_cache(db, monkeypatch, ledger_csv):
    from qaechi.parser.pipeline import run_job

    monkeypatch.setenv("QAECHI_SOURCE_DIR", str(ledger_csv.parent))
    monkeypatch.setenv("QAECHI_CACHE", "on")
    assert cache.backend_name() == db.backend
    run = uuid.uuid4().hex[:8]
    ledger_csv.write_text(ledger_csv.read_text(encoding="utf-8") + f"Run {run},1,1" + chr(10),
                          encoding="utf-8")  # a file no earlier run has cached
    results = []
    for doc in (f"first-{run}", f"second-{run}"):
        job_id = str(uuid.uuid4())
        db.insert_job(job_id, req(doc))
        results.append(run_job(job_id, req(doc)))
    first, second = results
    assert not any(n.startswith("cache:") for n in first.notes)
    assert second.notes[-1].startswith(f"cache: reused result {first.id}")
    assert db.get_result(second.id).document_id == f"second-{run}"

    key = f"expired-{run}"
    db.cache_put(key, first, 1)
    assert db.cache_get(key) is not None
    time.sleep(1.5)
    assert db.cache_get(key) is None
    db.cache_put(key, second, 60)  # overwrite an existing key
    assert db.cache_get(key).id == second.id


def test_redis_cache_and_shared_rate_limit(monkeypatch, ledger_csv):
    if not REDIS:
        pytest.skip("QAECHI_TEST_REDIS_URL not set")
    client = redisconn.client(REDIS)
    model = f"test-model-{uuid.uuid4().hex[:8]}"
    a = ratelimit.RedisLimiter(client, rpm=2, tpm=0)
    b = ratelimit.RedisLimiter(redisconn.client(REDIS), rpm=2, tpm=0)
    assert a.try_acquire(model, 1) == 0 and b.try_acquire(model, 1) == 0
    assert 29 < a.try_acquire(model, 1) <= 30
    b.pause(model + "-p", 2)
    assert 1 < a.try_acquire(model + "-p", 1) <= 2

    monkeypatch.setenv("QAECHI_REDIS_URL", REDIS)
    monkeypatch.setenv("QAECHI_CACHE", "on")
    assert cache.backend_name() == "redis"
    from qaechi.parser import parse

    ledger_csv.write_text(ledger_csv.read_text(encoding="utf-8") + f"Run {model},1,1" + chr(10),
                          encoding="utf-8")
    first = parse(str(ledger_csv), "ledger", lines=True)
    second = parse(str(ledger_csv), "ledger", lines=True)
    assert second.notes[-1].startswith(f"cache: reused result {first.id}")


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
