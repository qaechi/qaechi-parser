# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""qaechi.parser.evidence: the public names qaechi-eval imports. The numbers are made up."""

import pytest
from pydantic import BaseModel

from qaechi.parser import config, evidence, llm


class Answer(BaseModel):
    text: str


class Model:
    name, sent = "fake", ""

    def model(self):
        return "fake-model"

    def structured(self, schema, messages):
        self.sent = messages[-1]["content"]
        return schema(text="ok")


@pytest.fixture
def model(monkeypatch):
    fake = Model()

    def provider(role="extract"):
        assert role == "grade"
        return fake

    monkeypatch.setattr(config, "llm_available", lambda role="extract": True)
    monkeypatch.setattr(llm, "provider", provider)
    return fake


def test_pages_and_quotes(tmp_path):
    path = tmp_path / "quote.txt"
    path.write_text("견적서\n합계  1,320,000원", encoding="utf-8")
    pages = evidence.read_pages(str(path))
    assert [p.page_no for p in pages] == [1]
    assert evidence.quote_in_source("합계 1,320,000원", pages)
    assert not evidence.quote_in_source("합계 1,330,000원", pages)
    assert not evidence.quote_in_source(None, pages)


def test_quote_does_not_match_the_header_the_model_sees(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("본문", encoding="utf-8")
    assert not evidence.quote_in_source("p.1", evidence.read_pages(str(path)))


def test_value_in_quote():
    assert evidence.value_in_quote(1320000, "합계 1,320,000원", "integer") is True
    assert evidence.value_in_quote(1330000, "합계 1,320,000원", "integer") is False
    assert evidence.value_in_quote("2027-01-20", "1월 20일까지", "date") is None


def test_ask_model(model):
    assert evidence.ask_model(Answer, "system", "question").text == "ok"
    assert model.sent == "question"


def test_ask_model_masks_and_limits(model, monkeypatch):
    pytest.importorskip("qaechi.security")
    monkeypatch.setenv("QAECHI_MASK_FOR_MODEL", "always")
    evidence.ask_model(Answer, "system", "사업자등록번호: 123-45-67891")
    assert "123-45-67891" not in model.sent and "[BRN#1]" in model.sent
    monkeypatch.setattr(config, "llm_max_input_chars", lambda: 3)
    with pytest.raises(llm.InputTooLarge):
        evidence.ask_model(Answer, "system", "too long")
