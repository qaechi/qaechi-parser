# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""`anthropic` and `azure` providers, and grading on another model. No call leaves the machine."""

import json
from types import SimpleNamespace

import pytest
from pydantic import BaseModel, Field

from qaechi.parser import config, doctor, errors, llm, providers
from qaechi.parser.pipeline.extract import output_model
from qaechi.parser.schemas import FieldSpec

pytest.importorskip("anthropic")

from qaechi.parser.providers import anthropic as claude  # noqa: E402


class Answer(BaseModel):
    party: str | None = None
    confidence: float = Field(default=0.0, ge=0, le=1)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    for name in ("QAECHI_GRADE_PROVIDER", "QAECHI_GRADE_MODEL", "QAECHI_LLM_EFFORT",
                 "QAECHI_LLM_MAX_TOKENS", "ANTHROPIC_BASE_URL", "AZURE_OPENAI_ENDPOINT",
                 "AZURE_OPENAI_API_KEY", "OPENAI_API_VERSION"):
        monkeypatch.delenv(name, raising=False)
    providers._providers.clear()
    yield
    providers._providers.clear()


def reply(text='{"party": "Acme", "confidence": 0.9}', stop="end_turn", model="claude-opus-5-5",
          category=None):
    return SimpleNamespace(
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
        stop_reason=stop, stop_details=SimpleNamespace(category=category), model=model,
        usage=SimpleNamespace(input_tokens=120, output_tokens=30, cache_creation_input_tokens=None,
                              cache_read_input_tokens=5))


@pytest.fixture
def api(monkeypatch):
    """A fake Anthropic client. Returns the list of (endpoint, request) it was sent."""
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "anthropic")
    sent = []
    answers = []

    def create(endpoint):
        def call(**request):
            sent.append((endpoint, request))
            return answers.pop(0) if answers else reply(model=request["model"])
        return call

    fake = SimpleNamespace(messages=SimpleNamespace(create=create("messages")),
                           beta=SimpleNamespace(messages=SimpleNamespace(create=create("beta"))))
    monkeypatch.setattr(claude, "client", lambda timeout=None: fake)
    return SimpleNamespace(sent=sent, answers=answers)


def test_claude_answers_through_the_json_format_with_low_effort_and_fallback(api):
    out = llm.structured(Answer, "system rules", "Party: Acme")
    assert out == Answer(party="Acme", confidence=0.9)
    endpoint, request = api.sent[0]
    assert endpoint == "beta"
    assert request["betas"] == [claude.FALLBACK_BETA] and request["fallbacks"] == "default"
    assert request["model"] == "claude-opus-5-5"
    assert request["system"] == "system rules"
    assert request["messages"] == [{"role": "user", "content": "Party: Acme"}]
    assert request["output_config"]["effort"] == "low"
    assert request["output_config"]["format"]["type"] == "json_schema"
    assert request["max_tokens"] == 16_000
    assert "temperature" not in request and "thinking" not in request


def test_models_without_server_side_fallback_use_the_plain_endpoint(api, monkeypatch):
    monkeypatch.setenv("QAECHI_LLM_MODEL", "claude-haiku-5-5")
    monkeypatch.setenv("QAECHI_LLM_EFFORT", "medium")
    llm.structured(Answer, "s", "u")
    endpoint, request = api.sent[0]
    assert endpoint == "messages" and "fallbacks" not in request
    assert request["output_config"]["effort"] == "medium"


def test_unknown_effort_falls_back_to_low(monkeypatch):
    monkeypatch.setenv("QAECHI_LLM_EFFORT", "extreme")
    assert config.llm_effort() == "low"


def test_every_property_is_required_but_null_stays_allowed():
    schema = claude.required_schema(output_model([FieldSpec(name="amount", kind="integer")], True))
    field = schema["$defs"]["Field_amount"]
    assert set(field["required"]) == {"quote", "page", "confidence", "value"}
    assert {"type": "null"} in field["properties"]["quote"]["anyOf"]
    assert set(schema["required"]) == {"amount", "lines", "total"}
    assert json.dumps(schema)  # sendable as is


def test_usage_counts_cached_input_tokens(api, metrics):
    llm.structured(Answer, "s", "u")
    tokens = {p.attributes["type"]: p.value for p in metrics("qaechi.llm.tokens")}
    assert tokens == {"input": 125, "output": 30}


@pytest.mark.parametrize("answer, text", [
    (reply(stop="refusal", category="cyber"), "declined the request (refusal, category cyber)"),
    (reply(stop="max_tokens"), "QAECHI_LLM_MAX_TOKENS=16000"),
    (reply(text='{"party": "Acme", "confidence": 7}'), "did not answer in the requested format"),
])
def test_refusals_cut_answers_and_bad_values_fail_as_upstream_errors(api, answer, text):
    api.answers.append(answer)
    with pytest.raises(claude.ClaudeError, match=text.replace("(", r"\(").replace(")", r"\)")) as exc:
        llm.structured(Answer, "s", "u")
    assert errors.error_code(exc.value) == "upstream_error"


def test_a_fallback_answer_is_logged(api, caplog):
    api.answers.append(reply(model="claude-opus-4-8"))
    assert llm.structured(Answer, "s", "u").party == "Acme"
    assert "claude-opus-4-8 answered instead" in caplog.text


def test_sdk_errors_are_upstream_errors():
    import anthropic
    import httpx

    exc = anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com"))
    assert errors.error_code(exc) == "upstream_error"


def models_api(monkeypatch, outcome):
    import anthropic
    import httpx

    def retrieve(model):
        if outcome == "ok":
            return SimpleNamespace(id=model)
        response = httpx.Response(outcome, request=httpx.Request("GET", "https://x/v1/models/m"))
        cls = {401: anthropic.AuthenticationError, 404: anthropic.NotFoundError}[outcome]
        raise cls("no", response=response, body=None)

    fake = SimpleNamespace(models=SimpleNamespace(retrieve=retrieve))
    fake.with_options = lambda **_: fake
    monkeypatch.setattr(claude, "client", lambda timeout=None: fake)


@pytest.mark.parametrize("outcome, state, text", [
    ("ok", "ok", "anthropic  claude-opus-5-5  effort low"),
    (401, "fail", "did not accept the credentials"),
    (404, "fail", "no such model"),
])
def test_doctor_looks_the_claude_model_up(monkeypatch, outcome, state, text):
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "anthropic")
    models_api(monkeypatch, outcome)
    check = doctor.llm()
    assert (check.state, text in check.summary) == (state, True)


def test_azure_needs_endpoint_key_and_version(monkeypatch):
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "azure")
    monkeypatch.setenv("QAECHI_LLM_MODEL", "extract-deploy")
    assert not config.llm_available()
    check = doctor.llm()
    assert check.state == "fail"
    assert "AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY, OPENAI_API_VERSION" in check.summary


def test_azure_calls_the_deployment(monkeypatch):
    pytest.importorskip("langchain_openai")
    from qaechi.parser.providers import azure

    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "azure")
    monkeypatch.setenv("QAECHI_LLM_MODEL", "extract-deploy")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://res.openai.azure.com")
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "k")
    monkeypatch.setenv("OPENAI_API_VERSION", "2025-04-01-preview")
    assert config.llm_available()
    seen = []

    class Chat:
        def with_structured_output(self, schema, method, include_raw):
            assert method == "function_calling"
            return SimpleNamespace(invoke=lambda messages: {
                "raw": SimpleNamespace(usage_metadata={"input_tokens": 3, "output_tokens": 2}),
                "parsed": Answer(party="Acme"), "parsing_error": None})

    monkeypatch.setattr(azure, "chat_model", lambda deployment: seen.append(deployment) or Chat())
    assert llm.structured(Answer, "s", "u").party == "Acme"
    assert seen == ["extract-deploy"]
    assert config.llm_endpoint() == "https://res.openai.azure.com"


def test_grade_settings_default_to_the_extract_settings(monkeypatch):
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "ollama")
    assert (config.llm_provider("grade"), config.llm_model("grade")) == ("ollama", "qwen3.8:27b")
    assert not config.grade_separate()
    monkeypatch.setenv("QAECHI_GRADE_PROVIDER", "anthropic")
    assert config.llm_model("grade") == "claude-opus-5-5"  # the grade provider's own default
    monkeypatch.setenv("QAECHI_GRADE_MODEL", "claude-sonnet-5-5")
    assert config.llm_model("grade") == "claude-sonnet-5-5"
    assert config.grade_separate()
    assert config.llm_model() == "qwen3.8:27b"


def test_grade_goes_to_its_own_provider(api, monkeypatch):
    from qaechi.parser.pipeline.grade import Verdict

    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("QAECHI_GRADE_PROVIDER", "anthropic")
    monkeypatch.setenv("QAECHI_GRADE_MODEL", "claude-sonnet-5-5")
    api.answers.append(reply(text='{"binary_score": "yes"}', model="claude-sonnet-5-5"))
    assert llm.structured(Verdict, "s", "u", role="grade").binary_score == "yes"
    assert api.sent[0][1]["model"] == "claude-sonnet-5-5"
    assert llm.provider().name == "ollama" and llm.provider("grade").name == "anthropic"


def test_an_unknown_grade_provider_turns_grading_off(monkeypatch):
    monkeypatch.setenv("QAECHI_GRADE_PROVIDER", "gemini")
    assert not config.llm_available("grade")
    check = doctor.grade()
    assert check is not None and check.state == "fail"
    assert "QAECHI_GRADE_PROVIDER=gemini" in check.summary


def test_doctor_shows_a_grade_line_only_when_grading_is_separate(monkeypatch):
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "anthropic")
    assert doctor.grade() is None
    monkeypatch.setenv("QAECHI_GRADE_MODEL", "claude-sonnet-5-5")
    models_api(monkeypatch, "ok")
    check = doctor.grade()
    assert check.name == "Grade" and check.state == "ok" and "claude-sonnet-5-5" in check.summary


def test_cache_key_names_effort_and_the_grade_model(tmp_path, monkeypatch):
    from qaechi.parser import cache
    from qaechi.parser.schemas import JobRequest

    path = tmp_path / "doc.txt"
    path.write_text("Party: Acme", encoding="utf-8")
    req = JobRequest(document_id="d", source="doc.txt", doc_type="contract")

    def key():
        return cache.key_for(str(path), req, None)

    default = key()
    monkeypatch.setenv("QAECHI_GRADE_MODEL", "gpt-4o-mini")  # same as extraction
    assert key() == default
    monkeypatch.setenv("QAECHI_GRADE_PROVIDER", "anthropic")
    graded = key()
    assert graded != default
    monkeypatch.setenv("QAECHI_GRADE_MODEL", "claude-sonnet-5-5")
    assert key() != graded

    monkeypatch.delenv("QAECHI_GRADE_PROVIDER")
    monkeypatch.delenv("QAECHI_GRADE_MODEL")
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "anthropic")
    low = key()
    monkeypatch.setenv("QAECHI_LLM_EFFORT", "high")
    assert key() != low


def test_health_names_the_grade_model(monkeypatch):
    pytest.importorskip("fastapi")
    from qaechi.parser import api as service

    monkeypatch.setenv("QAECHI_GRADE_PROVIDER", "anthropic")
    body = service.health()
    assert (body["grade_provider"], body["grade_model"]) == ("anthropic", "claude-opus-5-5")
