# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""The `ollama` provider against a fake Ollama server (httpx.MockTransport)."""

import json

import httpx
import pytest
from pydantic import BaseModel

from qaechi.parser import config, errors, llm
from qaechi.parser.providers import UnknownProvider, get, ollama


class Answer(BaseModel):
    party: str | None = None


class FakeOllama:
    """Answers /api/show and /api/chat. `chats` is a list of replies, used in order."""

    def __init__(self, chats, context_length=32_768, capabilities=("completion", "tools")):
        self.chats = list(chats)
        self.context_length = context_length
        self.capabilities = list(capabilities)
        self.requests: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append({"path": request.url.path, **body})
        if request.url.path == "/api/show":
            return httpx.Response(200, json={
                "model_info": {"qwen3.context_length": self.context_length},
                "capabilities": self.capabilities})
        reply = self.chats.pop(0)
        if isinstance(reply, httpx.Response):
            return reply
        return httpx.Response(200, json=reply)

    @property
    def chat_requests(self):
        return [r for r in self.requests if r["path"] == "/api/chat"]


def reply(content, prompt=100, out=20, done_reason="stop"):
    return {"message": {"role": "assistant", "content": content},
            "prompt_eval_count": prompt, "eval_count": out, "done_reason": done_reason}


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "ollama")
    ollama.reset_for_tests()

    def install(fake):
        monkeypatch.setattr(ollama, "_client", lambda *_: httpx.Client(
            base_url="http://ollama.test", transport=httpx.MockTransport(fake.handler)))
        return fake

    yield install
    ollama.reset_for_tests()


def test_provider_choice_and_default_model(monkeypatch):
    assert get().name == "openai"
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "Ollama")
    assert get().name == "ollama"
    assert config.llm_model() == "qwen3.8:27b"
    monkeypatch.setenv("QAECHI_LLM_MODEL", "gemma4:12b")
    assert config.llm_model() == "gemma4:12b"


def test_unknown_provider_turns_extraction_off(monkeypatch):
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "olama")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    with pytest.raises(UnknownProvider):
        get()
    assert config.llm_available() is False


def test_structured_sends_schema_context_and_no_temperature_drift(server):
    fake = server(FakeOllama([reply('{"party": "Acme"}')]))
    out = llm.structured(Answer, "system", "Party: Acme")
    assert out == Answer(party="Acme")
    (chat,) = fake.chat_requests
    assert chat["model"] == "qwen3.8:27b"
    assert chat["format"] == ollama.required_format(Answer)
    assert chat["format"]["required"] == ["party"]
    assert chat["options"] == {"temperature": 0, "num_ctx": ollama.MIN_CTX}
    assert chat["stream"] is False and chat["keep_alive"] == "10m"
    assert "think" not in chat  # the model has no thinking capability


def test_format_requires_every_key_so_quotes_are_written():
    # A small model leaves optional keys out; with `quote` optional no value had a quote.
    from qaechi.parser.pipeline.extract import output_model
    from qaechi.parser.schemas import FieldSpec

    schema = ollama.required_format(output_model([FieldSpec(name="fee", kind="integer")], False))
    assert schema["required"] == ["fee"]
    (cited,) = [d for name, d in schema["$defs"].items() if name.startswith("Field_fee")]
    assert set(cited["required"]) == {"quote", "page", "confidence", "value"}
    # Required is not non-null: the model may still answer null where nothing was found.
    assert {"type": "null"} in cited["properties"]["quote"]["anyOf"]


def test_the_grade_answer_is_held_to_yes_or_no():
    # Free text let a small model answer ":" here, read as "no", and extract again.
    from qaechi.parser.pipeline.grade import Verdict

    schema = ollama.required_format(Verdict)
    assert schema["properties"]["binary_score"]["enum"] == ["yes", "no"]
    assert schema["required"] == ["binary_score"]


def test_think_is_sent_only_to_models_that_have_it(server, monkeypatch):
    fake = server(FakeOllama([reply('{}'), reply('{}')],
                             capabilities=("completion", "tools", "thinking")))
    llm.structured(Answer, "s", "u")
    monkeypatch.setenv("QAECHI_LLM_THINK", "high")
    llm.structured(Answer, "s", "u")
    assert [r["think"] for r in fake.chat_requests] == [False, "high"]


def test_context_grows_with_input_and_stops_at_the_cap(monkeypatch):
    info = ollama.ModelInfo(context_length=262_144, capabilities=frozenset())
    assert ollama.context_for(1_000, ollama.max_context(info)) == ollama.MIN_CTX
    assert ollama.context_for(100_000, ollama.max_context(info)) == 65_536
    monkeypatch.setenv("QAECHI_OLLAMA_MAX_CTX", "32768")
    assert ollama.context_for(50_000, ollama.max_context(info)) == 32_768
    with pytest.raises(ollama.ContextTooSmall) as err:
        ollama.context_for(100_000, ollama.max_context(info))
    assert errors.error_code(err.value) == "source_too_large"


def test_a_cut_prompt_is_retried_with_a_larger_context(server):
    # The first answer used the whole context: Ollama dropped the start of the document.
    fake = server(FakeOllama([reply('{"party": "wrong"}', prompt=8_000, out=192),
                              reply('{"party": "Acme"}', prompt=9_000)]))
    out = llm.structured(Answer, "s", "x" * 1_000)
    assert out == Answer(party="Acme")
    assert [r["options"]["num_ctx"] for r in fake.chat_requests] == [8_192, 16_384]


def test_a_cut_prompt_at_the_model_limit_fails(server):
    server(FakeOllama([reply('{"party": "wrong"}', prompt=8_100, out=92)], context_length=8_192))
    with pytest.raises(ollama.ContextTooSmall):
        llm.structured(Answer, "s", "x" * 1_000)


def test_an_answer_out_of_format_is_tried_twice(server):
    fake = server(FakeOllama([reply("not json"), reply('{"party": "Acme"}')]))
    assert llm.structured(Answer, "s", "u") == Answer(party="Acme")
    assert len(fake.chat_requests) == 2

    server(FakeOllama([reply("not json"), reply('{"party": 1}')]))
    with pytest.raises(ollama.OllamaError) as err:
        llm.structured(Answer, "s", "u")
    assert errors.error_code(err.value) == "upstream_error"


def test_missing_model_says_how_to_pull_it(server):
    server(FakeOllama([httpx.Response(404, json={"error": "model not found"})]))
    ollama._info[(config.ollama_url(), "qwen3.8:27b")] = ollama.ModelInfo(8_192, frozenset())
    with pytest.raises(ollama.OllamaError, match="ollama pull qwen3.8:27b"):
        llm.structured(Answer, "s", "u")


def test_server_down_names_the_address(monkeypatch):
    monkeypatch.setenv("QAECHI_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("QAECHI_OLLAMA_URL", "http://127.0.0.1:9/")
    ollama.reset_for_tests()

    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    monkeypatch.setattr(ollama, "_client", lambda *_: httpx.Client(
        base_url=config.ollama_url(), transport=httpx.MockTransport(refuse)))
    with pytest.raises(ollama.OllamaError, match="http://127.0.0.1:9. Start it"):
        llm.structured(Answer, "s", "u")


def test_tokens_are_summed_over_retries_and_the_call_is_timed(server, monkeypatch):
    calls = []
    monkeypatch.setattr(llm.telemetry, "record_llm_call", lambda *a: calls.append(a))
    server(FakeOllama([reply('{"party": "wrong"}', prompt=8_000, out=192),
                       reply('{"party": "Acme"}', prompt=9_000, out=20)]))
    llm.structured(Answer, "s", "x" * 1_000)
    ((call, provider, model, seconds, tokens_in, tokens_out),) = calls
    assert (call, provider, model) == ("chat", "ollama", "qwen3.8:27b")
    assert (tokens_in, tokens_out) == (17_000, 212) and seconds >= 0
