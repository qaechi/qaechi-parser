# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""QAECHI_MASK_OUTPUT and FieldSpec.sensitive: ID numbers covered in the stored result, after
the quote check. Every number here is made up."""

import importlib.util
import json

import pytest

from qaechi.parser import cache, cli, config, doctor, llm, parse
from qaechi.parser.pipeline import masking, output_mask
from qaechi.parser.schemas import JobRequest

pytest.importorskip("qaechi.security")

BRN, ACCOUNT, RRN = "123-45-67891", "110-123-456789", "900101-1234567"
TEXT = (f"공급계약서\n사업자등록번호: {BRN}\n대표자 주민등록번호: {RRN}\n입금계좌번호: {ACCOUNT}\n"
        "계약금액 132,000,000원")
FIELDS = [{"name": "business_no"}, {"name": "resident_no"}, {"name": "amount", "kind": "integer"}]
ANSWER = {"business_no": {"value": BRN, "quote": f"사업자등록번호: {BRN}", "confidence": 0.9},
          "resident_no": {"value": RRN, "quote": f"대표자 주민등록번호: {RRN}", "confidence": 0.9},
          "amount": {"value": 132000000, "quote": "계약금액 132,000,000원", "confidence": 0.9}}


class Fake:
    name = "fake"

    def __init__(self, data):
        self.data = data

    def model(self):
        return "fake-model"

    def available(self):
        return True

    def structured(self, schema, messages):
        return schema.model_validate({"binary_score": "yes"} if schema.__name__ == "Verdict"
                                     else self.data)


@pytest.fixture
def run(monkeypatch, tmp_path):
    def go(data=ANSWER, fields=FIELDS, **kwargs):
        monkeypatch.setattr(config, "llm_available", lambda role="extract": True)
        monkeypatch.setattr(llm, "provider", lambda role="extract": Fake(data))
        path = tmp_path / "doc.txt"
        path.write_text(TEXT, encoding="utf-8")
        return parse(str(path), "contract", fields=fields, **kwargs)

    return go


def dumped(result):
    return json.dumps(result.model_dump(mode="json", by_alias=True), ensure_ascii=False)


def test_off_by_default_stores_quotes_as_read(run):
    result = run()
    assert result.fields["resident_no"].provenance.quote.endswith(RRN)
    assert result.fields["resident_no"].provenance.masked is False
    # The LLM route always reports its checks, with nothing found here.
    assert result.security is not None and result.security.masked_in_output == {}


def test_quotes_are_covered_and_values_kept(run, monkeypatch):
    monkeypatch.setenv("QAECHI_MASK_OUTPUT", "rrn,brn")
    result = run()
    rrn, brn = result.fields["resident_no"], result.fields["business_no"]
    assert rrn.provenance.quote == "대표자 주민등록번호: 900101-1******"
    assert brn.provenance.quote == "사업자등록번호: 123-45-*****"
    assert rrn.provenance.masked and brn.provenance.masked
    assert not result.fields["amount"].provenance.masked
    # The caller asked for the values, so they stay.
    assert (rrn.value, brn.value) == (RRN, BRN)
    # The quote check ran on the full quotes.
    assert result.quote_check.checked == 3 and result.quote_check.not_in_source == []
    assert result.groundedness == "yes"
    assert result.security.masked_in_output == {"brn": 1, "rrn": 1}
    assert any(n.startswith("masked in the stored result: ") for n in result.notes)


def test_sensitive_field_covers_the_value_without_the_setting(run):
    fields = [{**FIELDS[1], "sensitive": True}, FIELDS[0]]
    result = run(fields=fields)
    rrn = result.fields["resident_no"]
    assert rrn.value == "900101-1******" and rrn.provenance.quote.endswith("900101-1******")
    assert rrn.provenance.masked
    # Other fields are left alone when QAECHI_MASK_OUTPUT is empty.
    assert result.fields["business_no"].provenance.quote.endswith(BRN)
    assert result.security.masked_in_output == {"rrn": 1}
    assert RRN not in dumped(result)


def test_sensitive_number_is_covered_where_other_fields_quote_it(run):
    # Two fields, a line and the total read from the same line of the document.
    row = {"quote": f"대표자 주민등록번호: {RRN}", "confidence": 0.9}
    data = {"resident_no": {"value": RRN, **row}, "title": {"value": "대표자", **row},
            "lines": [{"label": f"대표자 {RRN}", "amount": None, **row}],
            "total": {"label": "합계", "amount": None, **row}}
    # `title` comes first, so the order of the fields must not matter.
    fields = [{"name": "title"}, {**FIELDS[1], "sensitive": True}]
    result = run(data=data, fields=fields, lines=True)
    assert RRN not in dumped(result)
    assert result.fields["title"].value == "대표자"
    assert result.fields["title"].provenance.masked
    assert result.lines[0].label == "대표자 900101-1******"
    assert result.lines[0].amount.provenance.masked and result.total.provenance.masked
    assert result.quote_check.not_in_source == []
    assert result.security.masked_in_output == {"rrn": 1}


def test_sensitive_field_covers_kinds_the_setting_does_not_name(run, monkeypatch):
    monkeypatch.setenv("QAECHI_MASK_OUTPUT", "brn")
    result = run(fields=[FIELDS[0], {**FIELDS[1], "sensitive": True}])
    assert RRN not in dumped(result)
    assert result.fields["resident_no"].value == "900101-1******"
    assert result.security.masked_in_output == {"brn": 1, "rrn": 1}


def test_line_labels_are_covered(run, monkeypatch):
    monkeypatch.setenv("QAECHI_MASK_OUTPUT", "account")
    data = {"lines": [{"label": f"입금계좌 {ACCOUNT}", "amount": 132000000,
                       "quote": "계약금액 132,000,000원", "confidence": 0.9}]}
    result = run(data=data, fields=[], lines=True)
    assert ACCOUNT not in dumped(result)
    assert result.lines[0].amount.value == 132000000


def test_sensitive_value_written_without_hyphens_is_covered(run):
    data = {"business_no": {"value": "1234567891", "quote": f"사업자등록번호: {BRN}",
                            "confidence": 0.9}}
    result = run(data=data, fields=[{"name": "business_no", "sensitive": True}])
    assert result.fields["business_no"].value == "12345*****"


def test_numbers_in_notes_are_covered_too(run, monkeypatch):
    monkeypatch.setenv("QAECHI_MASK_OUTPUT", "default")
    # A value its quote does not show gets a note that repeats value and quote.
    data = {"resident_no": {"value": "900101-1234568", "quote": f"주민등록번호: {RRN}",
                            "confidence": 0.9}}
    result = run(data=data, fields=[FIELDS[1]])
    text = dumped(result)
    assert RRN not in text and "is not what its quote" in text


def test_default_means_the_mask_kinds_list(monkeypatch):
    monkeypatch.setenv("QAECHI_MASK_OUTPUT", "default,phone")
    assert config.mask_output() == (*config.MASK_KINDS, "phone")
    monkeypatch.setenv("QAECHI_MASK_OUTPUT", "off")
    assert config.mask_output() == ()


def test_unknown_kind_stops_the_command_and_fails_doctor(monkeypatch, capsys):
    monkeypatch.setenv("QAECHI_MASK_OUTPUT", "rrn,ssn")
    assert cli._masking_ready() is False
    assert "QAECHI_MASK_OUTPUT is set, but QAECHI_MASK_OUTPUT has ssn" in capsys.readouterr().err
    assert doctor.stored().state == "fail"
    with pytest.raises(masking.MaskingUnavailable):
        output_mask.check_request([])


def test_sensitive_field_without_the_extra_fails_the_job(monkeypatch):
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec",
                        lambda name, *a: None if name == "qaechi.security" else real(name, *a))
    req = JobRequest(document_id="d", source="s", doc_type="t",
                     fields=[{"name": "resident_no", "sensitive": True}])
    with pytest.raises(masking.MaskingUnavailable, match="sensitive"):
        output_mask.check_request(req.fields)
    output_mask.check_request([])  # nothing asked, nothing to fail


def test_cache_key_keeps_old_keys_and_follows_the_setting(monkeypatch, tmp_path):
    path = tmp_path / "doc.txt"
    path.write_text(TEXT, encoding="utf-8")
    plain = JobRequest(document_id="d", source="s", doc_type="t", fields=[{"name": "x"}])
    base = cache.key_for(str(path), plain, None)
    # `sensitive: false` is the old request, so it is the old key.
    assert cache.key_for(str(path), JobRequest(document_id="d", source="s", doc_type="t",
                                               fields=[{"name": "x", "sensitive": False}]),
                         None) == base
    assert cache.key_for(str(path), JobRequest(document_id="d", source="s", doc_type="t",
                                               fields=[{"name": "x", "sensitive": True}]),
                         None) != base
    monkeypatch.setenv("QAECHI_MASK_OUTPUT", "rrn")
    assert cache.key_for(str(path), plain, None) != base


def test_doctor_line(monkeypatch):
    assert doctor.stored().state == "off"
    monkeypatch.setenv("QAECHI_MASK_OUTPUT", "rrn,brn")
    check = doctor.stored()
    assert (check.state, check.summary) == ("ok", "quotes covered: rrn,brn")
