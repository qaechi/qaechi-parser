# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""OpenAI and any server with the OpenAI Chat Completions API and tool calling.

`OPENAI_BASE_URL` points it at another server (Gemini, vLLM, LM Studio, Ollama's `/v1`).
Structured output goes through function calling, which those servers support more widely
than JSON schema response formats.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Sequence
from typing import Any, TypeVar

from pydantic import BaseModel

from .. import config
from . import report_usage
from .check import Check

T = TypeVar("T", bound=BaseModel)


def chat_model(model: str | None = None) -> Any:
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=model or config.llm_model(),
        temperature=0,
        timeout=config.llm_timeout_seconds(),
        max_retries=config.llm_max_retries(),
    )


class OpenAIProvider:
    name = "openai"
    shows_schema = True

    def __init__(self, role: str = "extract") -> None:
        self.role = role

    def model(self) -> str:
        return config.llm_model(self.role)

    def available(self) -> bool:
        return (config.openai_api_key() is not None
                and importlib.util.find_spec("langchain_openai") is not None)

    def structured(self, schema: type[T], messages: Sequence[dict[str, str]]) -> T:
        runnable = chat_model(self.model()).with_structured_output(schema, method="function_calling",
                                                       include_raw=True)
        out = runnable.invoke(list(messages))
        usage = getattr(out.get("raw"), "usage_metadata", None) or {}
        report_usage(usage.get("input_tokens") or 0, usage.get("output_tokens") or 0)
        if out.get("parsing_error") is not None:
            raise out["parsing_error"]
        return out.get("parsed")

    def check(self, timeout: float) -> Check:
        """Lists the server's models (free) to test the address and the key. Sends no prompt."""
        model = self.model()
        url = config.openai_base_url()
        head = f"openai  {model}"
        key = config.openai_api_key()
        if key is None:
            return Check("LLM", "off", "no OPENAI_API_KEY, so documents without a parser come "
                         "back empty (stub mode)", "set OPENAI_API_KEY, or run a free local "
                         "model with QAECHI_LLM_PROVIDER=ollama")
        if importlib.util.find_spec("langchain_openai") is None:
            return Check("LLM", "fail", f"{head}  the llm extra is not installed",
                         'pip install "qaechi-parser[llm]"')
        import httpx

        try:
            resp = httpx.get(f"{url}/models", headers={"Authorization": f"Bearer {key}"},
                             timeout=timeout)
        except httpx.HTTPError as exc:
            return Check("LLM", "fail", f"{head}  cannot reach {url}: {type(exc).__name__}",
                         "check OPENAI_BASE_URL and the network")
        if resp.status_code in (401, 403):
            return Check("LLM", "fail", f"{head}  {url} refused the key ({resp.status_code})",
                         "check OPENAI_API_KEY")
        if resp.status_code != 200:
            return Check("LLM", "warn", f"{head}  {url} does not list models "
                         f"({resp.status_code}); the model was not checked")
        try:
            ids = {str(m.get("id", "")) for m in resp.json().get("data", [])}
        except (ValueError, AttributeError):
            ids = set()
        # Gemini lists `models/<id>`.
        if ids and not any(i == model or i.endswith(f"/{model}") for i in ids):
            return Check("LLM", "fail", f"{head}  not offered by {url}",
                         "check QAECHI_LLM_MODEL against the provider's model IDs")
        return Check("LLM", "ok", f"{head}  {url}")

