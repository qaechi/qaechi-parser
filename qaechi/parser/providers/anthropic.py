# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Claude through the Anthropic SDK (`QAECHI_LLM_PROVIDER=anthropic`).

Structured output is Claude's JSON output format (`output_config.format`): the API holds the
answer to the schema. Not tool calling, because current models refuse a forced tool choice,
and not an OpenAI-compatible endpoint, which does not hold the answer to a schema.

The schema is `anthropic.transform_schema` of the Pydantic model with every property made
required, as for Ollama: an optional `quote` is a quote a model may leave out, and then no
value can be checked against the source. Null is still allowed where the type allows it.
Bounds the JSON format cannot express (confidence between 0 and 1) are checked by the same
Pydantic model afterwards.

No temperature: current API versions refuse sampling settings. Thinking cannot be turned off
on current models; QAECHI_LLM_EFFORT (default low) sets how much of it there is.

A refusal, or an answer cut at QAECHI_LLM_MAX_TOKENS, fails the call. Neither is ever saved
as a result. On models that support it, a declined request is retried by the API on the model
Anthropic recommends for that kind of refusal (`fallbacks: "default"`); the model that
actually answered is logged.

Credentials come in the SDK's own order: ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, then a
profile from `ant auth login`. ANTHROPIC_BASE_URL points it at a gateway.
"""

from __future__ import annotations

import functools
import importlib.util
import logging
from collections.abc import Sequence
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from .. import config
from . import report_usage
from .check import Check

T = TypeVar("T", bound=BaseModel)

log = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Models the server-side fallback is offered for. Others answer a refusal as it is.
_FALLBACK_MODELS = ("claude-fable-5-1", "claude-fable-5-2", "claude-mythos-5-1",
                    "claude-mythos-5-2", "claude-opus-5", "claude-sonnet-5-5")


class ClaudeError(RuntimeError):
    error_code = "upstream_error"


def required_schema(schema: type[BaseModel]) -> dict[str, Any]:
    """The JSON output schema for `schema`, with every object property required."""
    import anthropic

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" and isinstance(node.get("properties"), dict):
                node["required"] = list(node["properties"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    out = anthropic.transform_schema(schema)
    walk(out)
    return out


def fallback_offered(model: str) -> bool:
    return model.startswith(_FALLBACK_MODELS)


@functools.lru_cache(maxsize=4)
def _client(timeout: float, max_retries: int, base_url: str | None) -> Any:
    import anthropic

    return anthropic.Anthropic(timeout=timeout, max_retries=max_retries, base_url=base_url)


def client(timeout: float | None = None) -> Any:
    return _client(float(timeout or config.llm_timeout_seconds()), config.llm_max_retries(),
                   config.anthropic_base_url())


def _text(response: Any) -> str:
    # Thinking blocks come first; the JSON is the text block.
    return "".join(b.text for b in response.content if getattr(b, "type", None) == "text")


def _report(response: Any) -> None:
    usage = getattr(response, "usage", None)
    if usage is None:
        return
    prompt = sum(int(getattr(usage, f, None) or 0) for f in
                 ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    report_usage(prompt, int(getattr(usage, "output_tokens", None) or 0))


class AnthropicProvider:
    name = "anthropic"
    shows_schema = True

    def __init__(self, role: str = "extract") -> None:
        self.role = role

    def model(self) -> str:
        return config.llm_model(self.role)

    def available(self) -> bool:
        # Credentials can also be an `ant auth login` profile, which only the SDK can read,
        # so choosing this provider is the setting. A missing key fails the call by name.
        return importlib.util.find_spec("anthropic") is not None

    def structured(self, schema: type[T], messages: Sequence[dict[str, str]]) -> T:
        model = self.model()
        system = "\n\n".join(m["content"] for m in messages if m.get("role") == "system")
        chat = [{"role": m["role"], "content": m["content"]}
                for m in messages if m.get("role") != "system"]
        request: dict[str, Any] = {
            "model": model,
            "max_tokens": config.llm_max_tokens(),
            "messages": chat,
            "output_config": {"effort": config.llm_effort(),
                              "format": {"type": "json_schema", "schema": required_schema(schema)}},
        }
        if system:
            request["system"] = system
        if fallback_offered(model):
            response = client().beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default",
                                                     **request)
        else:
            response = client().messages.create(**request)
        _report(response)

        stop = getattr(response, "stop_reason", None)
        if stop == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None) or "unspecified"
            raise ClaudeError(f"{model} declined the request (refusal, category {category})")
        if stop == "max_tokens":
            raise ClaudeError(f"{model} stopped at QAECHI_LLM_MAX_TOKENS="
                              f"{config.llm_max_tokens()} before the answer was complete")
        answered = getattr(response, "model", None)
        if answered and answered != model:
            log.warning("%s declined, %s answered instead (server-side fallback)", model, answered)
        try:
            return schema.model_validate_json(_text(response))
        except ValidationError as exc:
            raise ClaudeError(f"{model} did not answer in the requested format") from exc

    def check(self, timeout: float) -> Check:
        """Looks the model up (free) to test the key and the model ID. Sends no prompt."""
        model = self.model()
        head = f"anthropic  {model}"
        if not self.available():
            return Check("LLM", "fail", f"{head}  the llm extra is not installed",
                         'pip install "qaechi-parser[llm]"')
        import anthropic

        try:
            client(timeout).with_options(max_retries=0).models.retrieve(model)
        except anthropic.AuthenticationError:
            return Check("LLM", "fail", f"{head}  the API did not accept the credentials",
                         "run `ant auth login`, or set ANTHROPIC_API_KEY")
        except anthropic.NotFoundError:
            return Check("LLM", "fail", f"{head}  no such model",
                         "check QAECHI_LLM_MODEL against the Claude model IDs")
        except anthropic.APIConnectionError:
            where = config.anthropic_base_url() or "the Anthropic API"
            return Check("LLM", "fail", f"{head}  cannot reach {where}",
                         "check the network, or ANTHROPIC_BASE_URL")
        except anthropic.AnthropicError as exc:
            if "credentials" in str(exc).lower() or "api_key" in str(exc).lower():
                return Check("LLM", "fail", f"{head}  no credentials",
                             "run `ant auth login`, or set ANTHROPIC_API_KEY")
            return Check("LLM", "warn", f"{head}  the model was not checked: "
                         f"{type(exc).__name__}")
        return Check("LLM", "ok", f"{head}  effort {config.llm_effort()}")
