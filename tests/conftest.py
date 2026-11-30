import pytest

from qaechi.parser import store

ENV = ("QAECHI_INTERNAL_TOKEN", "QAECHI_SOURCE_DIR", "QAECHI_SOURCE_URL", "QAECHI_SOURCE_TOKEN",
       "OPENAI_API_KEY", "QAECHI_RETRIEVE", "QAECHI_REWRITE", "QAECHI_PLUGINS", "QAECHI_API_DOCS",
       "QAECHI_QUEUE", "QAECHI_DATABASE_URL", "QAECHI_KAFKA_BOOTSTRAP_SERVERS",
       "QAECHI_WORKER_MAX_ATTEMPTS")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("QAECHI_INTERNAL_TOKEN", "test-token")
    store.set_store(store.MemoryStore())
    yield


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
