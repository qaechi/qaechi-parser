# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Ollama through its own `/api/chat`, not the OpenAI-compatible `/v1`.

The reason is the context window. Ollama answers even when the prompt is longer than its
context: it drops the start of the document and says nothing. Through `/v1` the context
cannot be set per request, so a long document quietly loses its first pages and comes back
with `null` values that look like a weak model. Here each request asks for a context that
fits the input (`num_ctx`), and an answer whose prompt still filled the whole context is
treated as cut and retried with a larger one, or failed. It is never saved as a result.

Structured output uses Ollama's `format` with the Pydantic JSON schema, then the same
Pydantic model checks the answer. Ollama does not show that schema to the model, so the
fields and their descriptions also go into the prompt (`shows_schema`). Needs only `httpx`.
"""

from __future__ import annotations

import importlib.util
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from .. import config
from . import report_usage
from .check import Check

T = TypeVar("T", bound=BaseModel)

MIN_CTX = 8_192
# Room for the answer inside the context. Many fields with long quotes take a few thousand tokens.
OUTPUT_TOKENS = 4_096
# Characters per token used to size the context. English is about 4, Korean, Japanese and
# Chinese about 1 to 1.5. A guess that is too small is caught by `_cut` and retried larger.
CHARS_PER_TOKEN = 2
SCHEMA_ATTEMPTS = 2


class OllamaError(RuntimeError):
    error_code = "upstream_error"

    def __init__(self, message: str, reason: str = "error") -> None:
        super().__init__(message)
        self.reason = reason  # unreachable, no_model or error, for `doctor`


class ContextTooSmall(RuntimeError):
    error_code = "source_too_large"


@dataclass(frozen=True)
class ModelInfo:
    context_length: int
    capabilities: frozenset[str]


_info: dict[tuple[str, str], ModelInfo] = {}


def _client(timeout: float | None = None, url: str | None = None) -> Any:
    import httpx

    timeout = timeout or config.llm_timeout_seconds()
    return httpx.Client(base_url=url or config.ollama_url(),
                        timeout=httpx.Timeout(timeout, connect=min(10, timeout)))


def _post(path: str, body: dict[str, Any], timeout: float | None = None,
          url: str | None = None) -> dict[str, Any]:
    import httpx

    url = url or config.ollama_url()
    try:
        with _client(timeout, url) as client:
            resp = client.post(path, json=body)
    except httpx.ConnectError as exc:
        raise OllamaError(f"cannot reach Ollama at {url}. Start it with `ollama serve`, "
                          "or set QAECHI_OLLAMA_URL to where it runs.", "unreachable") from exc
    if resp.status_code == 404:
        model = body.get("model", "")
        raise OllamaError(f"Ollama at {url} has no model '{model}'. "
                          f"Download it with `ollama pull {model}`.", "no_model")
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("error") or resp.text
        except ValueError:
            detail = resp.text
        raise OllamaError(f"Ollama answered {resp.status_code}: {detail}")
    return resp.json()


def model_info(model: str, timeout: float | None = None) -> ModelInfo:
    """Context length and capabilities from `/api/show`, kept per server and model."""
    key = (config.ollama_url(), model)
    if key not in _info:
        data = _post("/api/show", {"model": model}, timeout)
        lengths = [v for k, v in (data.get("model_info") or {}).items()
                   if k.endswith(".context_length") and isinstance(v, int)]
        _info[key] = ModelInfo(context_length=max(lengths, default=MIN_CTX),
                               capabilities=frozenset(data.get("capabilities") or ()))
    return _info[key]


def reset_for_tests() -> None:
    _info.clear()


def max_context(info: ModelInfo) -> int:
    cap = config.ollama_max_ctx()
    return min(info.context_length, cap) if cap else info.context_length


def context_for(chars: int, limit: int) -> int:
    """The smallest power of two that holds the input and the answer, at least MIN_CTX."""
    need = math.ceil(chars / CHARS_PER_TOKEN) + OUTPUT_TOKENS
    size = max(MIN_CTX, 1 << (need - 1).bit_length())
    if size > limit:
        if need > limit:
            raise _too_large(chars, limit)
        size = limit
    return size


def _too_large(chars: int, limit: int) -> ContextTooSmall:
    return ContextTooSmall(
        f"{chars:,} characters do not fit a {limit:,}-token context. Turn on retrieval "
        "(QAECHI_RETRIEVE), use a model with a longer context, or raise QAECHI_OLLAMA_MAX_CTX "
        "if the machine has the memory.")


def _cut(answer: dict[str, Any], num_ctx: int, cached: int) -> bool:
    """Whether the prompt, or the answer, ran into the end of the context.

    Ollama counts only the prompt tokens it evaluated, so a prefix it reused from the last call
    (the system prompt) is not counted. `cached` allows for that.
    """
    used = int(answer.get("prompt_eval_count") or 0) + int(answer.get("eval_count") or 0)
    return used + cached >= num_ctx or answer.get("done_reason") == "length"


def required_format(schema: type[BaseModel]) -> dict[str, Any]:
    """The JSON schema for Ollama's `format`, with every property required.

    Ollama constrains the answer to this schema, and a small model writes only the keys it
    must: with `quote` optional it left the quote out of every value, so nothing could be
    checked against the source. Required here means the key is written; null is still
    allowed where the type allows it, and the answer is validated by the Pydantic model.

    A whole field is never null, only the value inside it: a small model asked for several
    fields otherwise wrote null for each one without looking in the document.
    """
    def walk(node: Any) -> None:
        if isinstance(node, dict):
            options = node.get("anyOf")
            if isinstance(options, list) and any("$ref" in option for option in options):
                node["anyOf"] = [o for o in options if o != {"type": "null"}]
            if node.get("type") == "object" and isinstance(node.get("properties"), dict):
                node["required"] = list(node["properties"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    out = schema.model_json_schema()
    walk(out)
    return out


def _think(info: ModelInfo) -> bool | str | None:
    if "thinking" not in info.capabilities:
        return None  # sending `think` to a model without it is an error on some versions
    value = config.llm_think()
    if value in ("off", "false", "0", "no"):
        return False
    if value in ("on", "true", "1", "yes"):
        return True
    return value  # a level, such as low or high


class OllamaProvider:
    name = "ollama"
    shows_schema = False  # `format` limits the answer; the model never reads it

    def __init__(self, role: str = "extract") -> None:
        self.role = role

    def model(self) -> str:
        return config.llm_model(self.role)

    def available(self) -> bool:
        # Choosing this provider is the setting; a server that is down fails the call
        # with a clear message instead of turning extraction off without a word.
        return importlib.util.find_spec("httpx") is not None

    def structured(self, schema: type[T], messages: Sequence[dict[str, str]]) -> T:
        model = self.model()
        info = model_info(model)
        limit = max_context(info)
        chars = sum(len(m.get("content") or "") for m in messages)
        cached = math.ceil(len(messages[0].get("content") or "") / CHARS_PER_TOKEN) \
            if messages and messages[0].get("role") == "system" else 0
        num_ctx = context_for(chars, limit)
        body: dict[str, Any] = {
            "model": model,
            "messages": list(messages),
            "stream": False,
            "format": required_format(schema),
            "keep_alive": config.ollama_keep_alive(),
        }
        think = _think(info)
        if think is not None:
            body["think"] = think

        error: ValidationError | None = None
        attempts = 0
        while attempts < SCHEMA_ATTEMPTS:
            body["options"] = {"temperature": 0, "num_ctx": num_ctx}
            answer = _post("/api/chat", body)
            report_usage(answer.get("prompt_eval_count") or 0, answer.get("eval_count") or 0)
            if _cut(answer, num_ctx, cached):
                if num_ctx >= limit:
                    raise _too_large(chars, limit)
                num_ctx = min(num_ctx * 2, limit)  # the guess was low; this does not use up a try
                continue
            attempts += 1
            try:
                return schema.model_validate_json((answer.get("message") or {}).get("content") or "")
            except ValidationError as exc:
                error = exc
        raise OllamaError(f"{model} did not answer in the requested format after "
                          f"{SCHEMA_ATTEMPTS} tries") from error

    def check(self, timeout: float) -> Check:
        model = self.model()
        head = f"ollama  {model}"
        if not self.available():
            return Check("LLM", "fail", head, 'pip install "qaechi-parser[parse]" (needs httpx)')
        try:
            info = model_info(model, timeout)
        except OllamaError as exc:
            url = config.ollama_url()
            if exc.reason == "unreachable":
                return Check("LLM", "fail", f"{head}  cannot reach {url}",
                             "start Ollama with `ollama serve`, or set QAECHI_OLLAMA_URL")
            if exc.reason == "no_model":
                return Check("LLM", "fail", f"{head}  not downloaded on {url}",
                             f"ollama pull {model}")
            return Check("LLM", "fail", f"{head}  {exc}")
        limit = max_context(info)
        context = f"{limit // 1024}K context"
        if limit < info.context_length:
            context += f" (model {info.context_length // 1024}K, QAECHI_OLLAMA_MAX_CTX)"
        think = config.llm_think()
        if think not in ("off", "false", "0", "no") and "thinking" not in info.capabilities:
            return Check("LLM", "warn", f"{head}  {context}",
                         f"{model} cannot reason first, so QAECHI_LLM_THINK={think} is ignored")
        thinking = f"thinking {think}" if "thinking" in info.capabilities else "no thinking"
        return Check("LLM", "ok", f"{head}  {context}, {thinking}")

