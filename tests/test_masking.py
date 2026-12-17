# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""QAECHI_MASK_FOR_MODEL: ID numbers stay out of what a model is sent, and come back in the
result with their quote still checked against the page. Every number here is made up."""

import importlib.util
import json

import pytest

from qaechi.parser import cache, cli, config, doctor, llm, parse
from qaechi.parser.pipeline import masking, nodes
from qaechi.parser.pipeline import retrieve as retrieval
from qaechi.parser.schemas import JobRequest

pytest.importorskip("qaechi.security")

BRN, ACCOUNT, RRN = "123-45-67891", "110-123-456789", "900101-1234567"
TEXT = (f"공급계약서\n대금은 {ACCOUNT} 로 보낸다.\n사업자등록번호: {BRN}\n대표자 주민등록번호: {RRN}\n"
        f"입금계좌번호: {ACCOUNT}\n담당자 연락처 02-555-0177\n계약금액 132,000,000원")
NUMBERS = (BRN, ACCOUNT, RRN, "110123456789")
FIELDS = [{"name": "business_no"}, {"name": "account"}, {"name": "amount", "kind": "integer"}]
ANSWER = {"business_no": {"value": "[BRN#1]", "quote": "사업자등록번호: [BRN#1]", "confidence": 0.9},
          "account": {"value": "[ACCOUNT#1]", "quote": "입금계좌번호: [ACCOUNT#1]", "confidence": 0.9},
          "amount": {"value": 132000000, "quote": "계약금액 132,000,000원", "confidence": 0.9}}


class Spy:
    """Answers with `data` and keeps what each role was sent."""

    name = "fake"

    def __init__(self, data, sent, role):
        self.data, self.sent, self.role = data, sent, role

    def model(self):
        return "fake-model"

    def available(self):
        return True

    def structured(self, schema, messages):
        self.sent.setdefault(self.role, []).append("\n".join(m["content"] for m in messages))
        data = {"binary_score": "yes"} if schema.__name__ == "Verdict" else self.data
        return schema.model_validate(data)


@pytest.fixture
def run(monkeypatch, tmp_path):
    def go(data=ANSWER, text=TEXT, fields=FIELDS, **kwargs):
        sent = {}
        monkeypatch.setattr(config, "llm_available", lambda role="extract": True)
        monkeypatch.setattr(llm, "provider", lambda role="extract": Spy(data, sent, role))
        path = tmp_path / "doc.txt"
        path.write_text(text, encoding="utf-8")
        return parse(str(path), "contract", fields=fields, **kwargs), sent

    return go


def test_off_by_default(run):
    _, sent = run()
    assert BRN in sent["extract"][0] and "[BRN#1]" not in sent["extract"][0]


def test_numbers_stay_out_and_come_back(run, monkeypatch, metrics):
    monkeypatch.setenv("QAECHI_MASK_FOR_MODEL", "external")
    result, sent = run()
    for role in ("extract", "grade"):
        assert len(sent[role]) == 1
        assert not [n for n in NUMBERS if n in sent[role][0]]
        assert "02-555-0177" in sent[role][0]  # phone is not in the default kinds
    # The mention before the labeled one is covered too.
    assert "대금은 [ACCOUNT#1] 로 보낸다." in sent["extract"][0]
    assert "Copy a mark exactly" in sent["extract"][0]

    assert result.fields["business_no"].value == BRN
    assert result.fields["business_no"].provenance.quote == f"사업자등록번호: {BRN}"
    assert result.fields["account"].value == ACCOUNT
    assert result.fields["amount"].value == 132000000
    assert result.quote_check.checked == 3 and result.quote_check.not_in_source == []
    assert result.groundedness == "yes"
    assert ("masked for the model: 1 rrn, 1 brn, 1 account (QAECHI_MASK_FOR_MODEL=external); "
            "the numbers were put back afterwards") in result.notes
    assert RRN not in result.model_dump_json()
    assert {p.attributes["kind"]: p.value for p in metrics("qaechi.security.masked")} == {
        "rrn": 1, "brn": 1, "account": 1}
    assert {p.attributes["stage"] for p in metrics("qaechi.security.masked")} == {"model"}


def test_changed_mark_drops_the_value(run, monkeypatch):
    monkeypatch.setenv("QAECHI_MASK_FOR_MODEL", "always")
    data = {**ANSWER, "business_no": {"value": "BRN 1", "quote": "사업자등록번호: [BRN 1]"},
            "account": {"value": "[ACCOUNT#7]", "quote": "입금계좌번호: [ACCOUNT#1]"}}
    result, _ = run(data)
    account = result.fields["account"]
    assert account.value is None and account.provenance is None and account.confidence == 0
    assert any(n.startswith("fields.account: the model changed or made up") for n in result.notes)
    # "BRN 1" is not a mark; with its quote gone nothing vouches for it.
    assert result.fields["business_no"].provenance is None
    assert result.groundedness == "unknown"


def test_lines_and_total(run, monkeypatch):
    monkeypatch.setenv("QAECHI_MASK_FOR_MODEL", "always")
    data = {"lines": [{"label": "송금 [ACCOUNT#1]", "amount": 5, "quote": "입금계좌번호: [ACCOUNT#1]"},
                      {"label": "송금 [ACCOUNT#9]", "amount": 5}],
            "total": {"label": "합계", "amount": 132000000, "quote": "계약금액 132,000,000원"}}
    result, _ = run(data, fields=[], lines=True)
    assert [ln.label for ln in result.lines] == [f"송금 {ACCOUNT}", ""]
    assert result.total.value == 132000000
    assert any(n.startswith("lines[1]: ") and "label was dropped" in n for n in result.notes)


def test_only_the_paid_grader_is_masked(run, monkeypatch):
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("QAECHI_GRADE_PROVIDER", "anthropic")
    monkeypatch.setenv("QAECHI_MASK_FOR_MODEL", "external")
    plain = {"business_no": {"value": BRN, "quote": f"사업자등록번호: {BRN}"},
             # The model left the hyphens out of the value.
             "account": {"value": "110123456789", "quote": f"입금계좌번호: {ACCOUNT}"}}
    result, sent = run(plain)
    assert BRN in sent["extract"][0] and "Copy a mark" not in sent["extract"][0]
    grade = sent["grade"][0]
    assert not [n for n in NUMBERS if n in grade]
    # The grader can still see that the value and the quote are the same number.
    assert "- account: [ACCOUNT#1] (quote: 입금계좌번호: [ACCOUNT#1])" in grade
    assert result.fields["business_no"].value == BRN


def test_everything_local_changes_nothing(run, monkeypatch):
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("QAECHI_MASK_FOR_MODEL", "external")
    result, sent = run({"business_no": {"value": BRN, "quote": f"사업자등록번호: {BRN}"}})
    assert BRN in sent["extract"][0] and BRN in sent["grade"][0]
    assert not any("masked" in n for n in result.notes)


def test_embeddings_are_masked(run, monkeypatch):
    monkeypatch.setenv("QAECHI_MASK_FOR_MODEL", "external")
    monkeypatch.setenv("QAECHI_RETRIEVE", "on")
    monkeypatch.setenv("QAECHI_RETRIEVE_MIN_CHARS", "1")
    monkeypatch.setattr(nodes.embeddings, "blocked_reason", lambda: None)
    embedded = []
    monkeypatch.setattr(llm, "embed", lambda texts: embedded.extend(texts) or [[1.0] for _ in texts])
    result, sent = run()
    assert retrieval.vector.index.has(result.document_id)
    assert any("[BRN#1]" in t for t in embedded)
    assert not [n for n in NUMBERS if any(n in t for t in embedded)]
    assert result.fields["business_no"].value == BRN


def test_kinds(run, monkeypatch):
    monkeypatch.setenv("QAECHI_MASK_FOR_MODEL", "always")
    monkeypatch.setenv("QAECHI_MASK_KINDS", "brn, phone")
    _, sent = run()
    assert "연락처 [PHONE#1]" in sent["extract"][0] and "[BRN#1]" in sent["extract"][0]
    assert RRN in sent["extract"][0]


@pytest.mark.parametrize("break_it, problem", [
    (lambda m: m.setenv("QAECHI_MASK_KINDS", "brn,ssn"), "QAECHI_MASK_KINDS has ssn"),
    (lambda m: m.setenv("QAECHI_MASK_KINDS", ","), "QAECHI_MASK_KINDS has no kinds"),
    (lambda m: m.setattr(masking.importlib.util, "find_spec", lambda name, *a: None),
     "the security extra is not installed"),
])
def test_nothing_is_sent_when_masking_cannot_work(run, monkeypatch, capsys, break_it, problem):
    monkeypatch.setenv("QAECHI_MASK_FOR_MODEL", "external")
    sent = {}
    with monkeypatch.context() as m:
        break_it(m)
        m.setattr(config, "llm_available", lambda role="extract": True)
        m.setattr(llm, "provider", lambda role="extract": Spy(ANSWER, sent, role))
        with pytest.raises(masking.MaskingUnavailable, match=problem):
            nodes.chunk({"req": JobRequest(document_id="d", source="a", doc_type="t"), "pages": []})
        assert doctor.masking().state == "fail"
        assert cli.main(["parse", "no-such-file.txt", "--doc-type", "t"]) == 2
    assert sent == {}
    assert problem in capsys.readouterr().err


@pytest.mark.parametrize("env, outside", [
    ({}, True),
    ({"OPENAI_BASE_URL": "http://localhost:8000/v1"}, False),
    ({"OPENAI_BASE_URL": "http://vllm:8000/v1"}, False),
    ({"OPENAI_BASE_URL": "http://10.0.3.7:8000/v1"}, False),
    ({"OPENAI_BASE_URL": "http://[::1]:8000/v1"}, False),
    ({"OPENAI_BASE_URL": "http://host.docker.internal:8000/v1"}, False),
    ({"OPENAI_BASE_URL": "https://llm.example.com/v1"}, True),
    ({"OPENAI_BASE_URL": "http://8.8.8.8/v1"}, True),
    ({"OPENAI_BASE_URL": "http://134744072/v1"}, True),
    ({"OPENAI_BASE_URL": "http://localhost@evil.example.com/v1"}, True),
    ({"OPENAI_BASE_URL": "http://localhost/v1", "OPENAI_API_BASE": "https://a.example.com"}, True),
    ({"QAECHI_LLM_PROVIDER": "ollama"}, False),
    ({"QAECHI_LLM_PROVIDER": "ollama", "QAECHI_OLLAMA_URL": "http://ollama:11434"}, False),
    ({"QAECHI_LLM_PROVIDER": "ollama", "QAECHI_OLLAMA_URL": "https://ollama.com"}, True),
    ({"QAECHI_LLM_PROVIDER": "ollama", "QAECHI_LLM_MODEL": "gpt-oss:120b-cloud"}, True),
    ({"QAECHI_LLM_PROVIDER": "anthropic"}, True),
    ({"QAECHI_LLM_PROVIDER": "azure", "AZURE_OPENAI_ENDPOINT": "https://x.openai.azure.com"}, True),
])
def test_external(monkeypatch, env, outside):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert config.external("extract") is outside


def test_external_embeddings(monkeypatch):
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "ollama")
    assert config.external("embed") is True
    monkeypatch.setenv("QAECHI_EMBEDDING_BASE_URL", "http://tei:8080/v1")
    assert config.external("embed") is False
    monkeypatch.delenv("QAECHI_EMBEDDING_BASE_URL")
    monkeypatch.setenv("QAECHI_EMBEDDING_PROVIDER", "ollama")
    assert config.external("embed") is False


def test_settings_and_cache_key(monkeypatch, tmp_path):
    assert config.mask_for_model() == "off"
    path = tmp_path / "a.txt"
    path.write_text("x", encoding="utf-8")
    req = JobRequest(document_id="d", source="a.txt", doc_type="t")
    keys = {cache.key_for(str(path), req, None)}
    for value, mode in (("External", "external"), ("typo", "always")):
        monkeypatch.setenv("QAECHI_MASK_FOR_MODEL", value)
        assert config.mask_for_model() == mode
        keys.add(cache.key_for(str(path), req, None))
    monkeypatch.setenv("QAECHI_MASK_KINDS", "brn")
    keys.add(cache.key_for(str(path), req, None))
    assert len(keys) == 4


def test_kinds_match_the_package():
    from qaechi.security import DEFAULT_KINDS

    assert config.mask_kinds() == DEFAULT_KINDS


def test_doctor(monkeypatch):
    monkeypatch.setattr(config, "llm_available", lambda role="extract": True)
    check = doctor.masking()
    assert (check.state, check.summary) == (
        "warn", "ID numbers go out as they are (extraction, grading)")
    assert "QAECHI_MASK_FOR_MODEL=external" in check.hint
    monkeypatch.setenv("QAECHI_MASK_FOR_MODEL", "external")
    assert doctor.masking().summary.startswith("external  extraction, grading: rrn,")
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "ollama")
    assert "nothing to cover" in doctor.masking().summary
    monkeypatch.delenv("QAECHI_MASK_FOR_MODEL")
    assert doctor.masking().state == "off"


def test_mask_table_is_not_in_the_result(run, monkeypatch):
    monkeypatch.setenv("QAECHI_MASK_FOR_MODEL", "always")
    result, _ = run()
    assert "Pseudonymizer" not in json.dumps(result.model_dump(mode="json"))
    assert importlib.util.find_spec("qaechi.security") is not None
