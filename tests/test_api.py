# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

import time

from fastapi.testclient import TestClient

from qaechi.parser.api import create_app

AUTH = {"X-Internal-Token": "test-token"}


def client() -> TestClient:
    return TestClient(create_app())


def wait(c: TestClient, job_id: str) -> dict:
    for _ in range(50):
        job = c.get(f"/jobs/{job_id}", headers=AUTH).json()
        if job["status"] in ("succeeded", "failed"):
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_health_needs_no_token():
    body = client().get("/health").json()
    assert body["status"] == "ok"
    assert body["stub_mode"] is True
    assert body["embedding_dim"] == 768
    assert (body["llm_provider"], body["llm_model"], body["embedding_provider"]) == (
        "openai", "gpt-4o-mini", "openai")
    assert "11434" not in str(body) and "api.openai.com" not in str(body)
    assert "ledger" in body["parsers"]


def test_routes_need_token():
    c = client()
    assert c.post("/jobs", json={}).status_code == 401
    assert c.get("/results", headers={"X-Internal-Token": "wrong"}).status_code == 401


def test_docs_are_off_by_default():
    assert client().get("/openapi.json").status_code == 404


def test_stub_job_invents_nothing():
    c = client()
    resp = c.post("/jobs", headers=AUTH, json={
        "documentId": "doc-1", "source": "a.pdf", "docType": "contract",
        "fields": [{"name": "party", "kind": "text"}],
    })
    assert resp.status_code == 202
    job = wait(c, resp.json()["jobId"])
    assert job["status"] == "succeeded"
    result = c.get(f"/results/{job['resultId']}", headers=AUTH).json()
    assert result["stub"] is True
    assert result["fields"]["party"]["value"] is None
    assert result["groundedness"] == "unknown"


def test_local_source_job(monkeypatch, ledger_csv):
    monkeypatch.setenv("QAECHI_SOURCE_DIR", str(ledger_csv.parent))
    c = client()
    resp = c.post("/jobs", headers=AUTH, json={
        "documentId": "doc-2", "source": ledger_csv.name, "docType": "ledger"})
    job = wait(c, resp.json()["jobId"])
    assert job["status"] == "succeeded"
    listed = c.get("/results?documentId=doc-2", headers=AUTH).json()
    assert listed["total"] == 1
    detail = c.get(f"/results/{listed['items'][0]['id']}", headers=AUTH).json()
    assert detail["total"]["value"] == 1_225_000
    assert detail["parserVersion"] == "ledger-1"


def test_path_traversal_fails_the_job(monkeypatch, tmp_path):
    monkeypatch.setenv("QAECHI_SOURCE_DIR", str(tmp_path))
    c = client()
    resp = c.post("/jobs", headers=AUTH, json={
        "documentId": "doc-3", "source": "../secret.csv", "docType": "ledger"})
    job = wait(c, resp.json()["jobId"])
    assert job["status"] == "failed"
    assert "invalid source path" in job["error"]


def test_limit_is_bounded():
    c = client()
    assert c.get("/results?limit=201", headers=AUTH).status_code == 422
    assert c.get("/results?limit=200", headers=AUTH).status_code == 200


def test_bad_field_name_is_rejected():
    resp = client().post("/jobs", headers=AUTH, json={
        "documentId": "d", "source": "a.pdf", "docType": "x",
        "fields": [{"name": "drop table;"}]})
    assert resp.status_code == 422
