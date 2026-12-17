# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

import pytest

from qaechi.parser import cache, ratelimit, sources, store

ENV = ("QAECHI_INTERNAL_TOKEN", "QAECHI_SOURCE_DIR", "QAECHI_SOURCE_URL", "QAECHI_SOURCE_TOKEN",
       "QAECHI_SOURCE_S3", "QAECHI_S3_ENDPOINT_URL", "QAECHI_SOURCE_MAX_MB",
       "OPENAI_API_KEY", "QAECHI_RETRIEVE", "QAECHI_REWRITE", "QAECHI_PLUGINS", "QAECHI_API_DOCS",
       "QAECHI_QUEUE", "QAECHI_DATABASE_URL", "QAECHI_KAFKA_BOOTSTRAP_SERVERS",
       "QAECHI_WORKER_MAX_ATTEMPTS", "QAECHI_REDIS_URL", "QAECHI_CACHE", "QAECHI_CACHE_TTL_SECONDS",
       "QAECHI_LLM_RPM", "QAECHI_LLM_TPM", "QAECHI_LLM_MAX_WAIT_SECONDS",
       "QAECHI_LLM_RATE_LIMIT_RETRIES", "QAECHI_OCR", "QAECHI_OCR_LANG", "QAECHI_OCR_MAX_PAGES",
       "QAECHI_OCR_DPI", "QAECHI_OCR_PAGE_TIMEOUT_SECONDS", "QAECHI_LLM_PROVIDER",
       "QAECHI_HIDDEN_TEXT", "QAECHI_INSTRUCTION_CHECK", "QAECHI_MASK_FOR_MODEL",
       "QAECHI_MASK_KINDS", "QAECHI_GRADE_PROVIDER", "QAECHI_GRADE_MODEL", "OPENAI_API_BASE",
       "ANTHROPIC_BASE_URL", "AZURE_OPENAI_ENDPOINT",
       "QAECHI_LLM_MODEL", "QAECHI_LLM_THINK", "QAECHI_OLLAMA_URL", "QAECHI_OLLAMA_MAX_CTX",
       "QAECHI_OLLAMA_KEEP_ALIVE", "QAECHI_EMBEDDING_PROVIDER", "QAECHI_EMBEDDING_BASE_URL",
       "QAECHI_EMBEDDING_API_KEY", "QAECHI_EMBEDDING_MODEL", "QAECHI_EMBEDDING_DIM", "OPENAI_BASE_URL",
       "QAECHI_OLLAMA_CONCURRENCY")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("QAECHI_INTERNAL_TOKEN", "test-token")
    store.set_store(store.MemoryStore())
    cache.reset_for_tests()
    ratelimit.set_limiter(None)
    sources.reset_for_tests()
    yield
    cache.reset_for_tests()
    ratelimit.set_limiter(None)


@pytest.fixture
def metrics():
    """In-memory OpenTelemetry metrics. Yields points(name) -> data points of that metric."""
    pytest.importorskip("opentelemetry.sdk")
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import InMemoryMetricReader
    from opentelemetry.sdk.trace import TracerProvider

    from qaechi.parser import telemetry

    telemetry.reset_for_tests()
    reader = InMemoryMetricReader()
    telemetry._install(TracerProvider().get_tracer("test"),
                       MeterProvider(metric_readers=[reader]).get_meter("test"))

    def points(name):
        out = []
        data = reader.get_metrics_data()
        for rm in data.resource_metrics if data else []:
            for sm in rm.scope_metrics:
                for m in sm.metrics:
                    if m.name == name:
                        out.extend(m.data.data_points)
        return out

    yield points
    telemetry.reset_for_tests()


@pytest.fixture
def ledger_csv(tmp_path):
    path = tmp_path / "ledger.csv"
    path.write_text(
        "Monthly statement,,\n"
        ",,\n"
        "Item,Qty,Amount\n"
        "Design work,1,\"1,200,000\"\n"
        "Hosting,12,30000\n"
        "Refund,1,(5000)\n"
        "Broken row,1,n/a\n"
        "Total,,1225000\n",
        encoding="utf-8",
    )
    return path
