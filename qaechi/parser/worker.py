# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Kafka worker: `qaechi-parser worker`.

Each process is one consumer in the group and runs one job at a time, so parsing (CPU heavy,
not thread friendly) scales with processes, replicas and topic partitions:

    parallel jobs = processes per replica x replicas  (at most the partition count)

Per message:
  1. Unreadable message      -> copy to the DLQ topic with the reason, commit, move on.
  2. Job already finished    -> skip (a redelivery), commit.
  3. Too many deliveries     -> mark the job failed, publish the result event, commit.
  4. Otherwise run the job, publish the result event, commit.

The offset is committed only after the job is saved. If the process dies mid-job, Kafka
redelivers it to another worker (bounded by QAECHI_WORKER_MAX_ATTEMPTS). Any error outside a
job (database or Kafka down) stops the process without committing, so the container restarts
and nothing is lost.
"""

from __future__ import annotations

import logging
import multiprocessing
import signal
import sys
import time
from collections.abc import Callable
from typing import Any

from . import config, registry, telemetry
from .jobqueue import Headers, carrier_from, decode_message, encode_result, headers_from, publish
from .store import Store, get_store

log = logging.getLogger(__name__)

Publish = Callable[[str, str, bytes, Headers], None]


def handle(value: bytes | None, headers: Headers | None, *, store: Store,
           send: Publish) -> str:
    """Process one job message. Returns the outcome; raises only for infrastructure errors."""
    try:
        msg = decode_message(value)
    except ValueError as exc:
        log.warning("unreadable job message, sent to DLQ: %s", exc)
        send(config.kafka_topic_dlq(), "", value or b"",
             [*(headers or []), ("qaechi-error", str(exc).encode())])
        return "dlq"

    job_id, req = msg.job_id, msg.request
    carrier = carrier_from(headers)
    if store.get_job(job_id) is None:
        # Published by another system (an outbox, a batch job), not through the HTTP API.
        store.insert_job(job_id, req)

    claim = getattr(store, "claim", None)
    if claim is not None:
        decision = claim(job_id, config.worker_max_attempts())
    else:
        job = store.get_job(job_id)
        decision = "done" if job and job.status in ("succeeded", "failed") else "run"

    if decision == "done":
        log.info("job %s already finished, skipping redelivery", job_id)
        return "duplicate"

    route = groundedness = None
    if decision == "run":
        from .pipeline import run_job

        with telemetry.remote_parent(carrier):
            result = run_job(job_id, req)
            out_headers = headers_from(telemetry.inject())
        if result is not None:
            route, groundedness = result.route, result.groundedness
    else:
        out_headers = headers_from(carrier)
        log.warning("job %s gave up after %d attempts", job_id, config.worker_max_attempts())

    job = store.get_job(job_id)
    if job is not None:
        send(config.kafka_topic_results(), req.document_id,
             encode_result(job, route, groundedness, msg.run_id), out_headers)
    return "processed" if decision == "run" else "gave_up"


def _send(topic: str, key: str, value: bytes, headers: Headers) -> None:
    publish(topic, key, value, headers)


def consume(stop: Callable[[], bool]) -> None:
    """Consume until stop() is true. Raises on infrastructure errors (caller exits non-zero)."""
    from confluent_kafka import Consumer, KafkaError

    from .jobqueue import client_conf

    telemetry.setup()
    registry.load_plugins()
    store = get_store()
    # A job may run up to the job timeout; give the poll loop that long plus a margin.
    poll_interval_ms = (config.job_timeout_seconds() + 300) * 1000
    consumer = Consumer({
        **client_conf(),
        "group.id": config.kafka_group_id(),
        "enable.auto.commit": False,
        "auto.offset.reset": "earliest",
        "partition.assignment.strategy": "cooperative-sticky",
        "max.poll.interval.ms": poll_interval_ms,
    })
    consumer.subscribe([config.kafka_topic_jobs()])
    log.info("worker consuming %s as group %s", config.kafka_topic_jobs(),
             config.kafka_group_id())
    try:
        while not stop():
            msg = consumer.poll(1.0)
            if msg is None:
                continue
            if msg.error():
                if msg.error().code() == KafkaError._PARTITION_EOF:
                    continue
                if msg.error().fatal():
                    raise RuntimeError(f"fatal Kafka error: {msg.error()}")
                log.warning("Kafka: %s", msg.error())
                continue
            outcome = handle(msg.value(), msg.headers(), store=store, send=_send)
            telemetry.record_message(outcome)
            consumer.commit(message=msg, asynchronous=False)
    finally:
        consumer.close()


def _child(index: int) -> None:
    logging.basicConfig(level=logging.INFO,
                        format=f"%(asctime)s %(levelname)s worker-{index} %(name)s %(message)s")
    stopping = False

    def on_signal(*_: Any) -> None:
        nonlocal stopping
        stopping = True  # finish the current job, commit, then leave

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    try:
        consume(lambda: stopping)
    except Exception:  # noqa: BLE001 - log and let the supervisor restart us
        logging.getLogger(__name__).exception("worker %d stopped on an error", index)
        sys.exit(1)


def run(processes: int) -> int:
    """Run `processes` consumers. Returns non-zero if any of them failed."""
    if processes <= 1:
        _child(0)
        return 0
    ctx = multiprocessing.get_context("spawn")
    procs = [ctx.Process(target=_child, args=(i,), name=f"qaechi-worker-{i}")
             for i in range(processes)]
    for p in procs:
        p.start()

    def forward(_signum: int, _frame: Any) -> None:
        # SIGTERM to each child: it finishes its current job, commits and exits.
        for p in procs:
            if p.is_alive():
                p.terminate()

    signal.signal(signal.SIGTERM, forward)
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # children get Ctrl-C from the terminal
    code = 0
    while any(p.is_alive() for p in procs):
        for p in procs:
            if not p.is_alive() and p.exitcode not in (0, None) and code == 0:
                # One consumer failed: stop the rest so the supervisor restarts the replica.
                code = p.exitcode or 1
                for other in procs:
                    if other.is_alive():
                        other.terminate()
        time.sleep(0.5)
    for p in procs:
        p.join()
    return code or (1 if any(p.exitcode for p in procs) else 0)
