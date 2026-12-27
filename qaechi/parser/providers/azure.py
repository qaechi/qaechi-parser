# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Azure OpenAI (`QAECHI_LLM_PROVIDER=azure`), for teams whose contract runs through Azure.

The standard Azure variables: AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY and
OPENAI_API_VERSION. QAECHI_LLM_MODEL is the deployment name, not the model name.
Structured output goes through function calling, as for `openai`.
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


def chat_model(deployment: str) -> Any:
    from langchain_openai import AzureChatOpenAI

    return AzureChatOpenAI(
        azure_deployment=deployment,
        temperature=0,
        timeout=config.llm_timeout_seconds(),
        max_retries=config.llm_max_retries(),
    )


class AzureProvider:
    name = "azure"
    shows_schema = True

    def __init__(self, role: str = "extract") -> None:
        self.role = role

    def model(self) -> str:
        return config.llm_model(self.role)

    def available(self) -> bool:
        return (config.azure_endpoint() is not None and config.azure_api_key() is not None
                and config.azure_api_version() is not None
                and importlib.util.find_spec("langchain_openai") is not None)

    def structured(self, schema: type[T], messages: Sequence[dict[str, str]]) -> T:
        runnable = chat_model(self.model()).with_structured_output(
            schema, method="function_calling", include_raw=True)
        out = runnable.invoke(list(messages))
        usage = getattr(out.get("raw"), "usage_metadata", None) or {}
        report_usage(usage.get("input_tokens") or 0, usage.get("output_tokens") or 0)
        if out.get("parsing_error") is not None:
            raise out["parsing_error"]
        return out.get("parsed")

    def check(self, timeout: float) -> Check:
        """Asks the resource for its models (free) to test the address and the key."""
        deployment = self.model()
        head = f"azure  {deployment}"
        missing = [name for name, value in (("AZURE_OPENAI_ENDPOINT", config.azure_endpoint()),
                                            ("AZURE_OPENAI_API_KEY", config.azure_api_key()),
                                            ("OPENAI_API_VERSION", config.azure_api_version()))
                   if value is None]
        if missing:
            return Check("LLM", "fail", f"{head}  {', '.join(missing)} not set",
                         "set the Azure OpenAI endpoint, key and API version")
        if importlib.util.find_spec("langchain_openai") is None:
            return Check("LLM", "fail", f"{head}  the llm extra is not installed",
                         'pip install "qaechi-parser[llm]"')
        import httpx

        endpoint = (config.azure_endpoint() or "").rstrip("/")
        where = config.public_endpoint(endpoint)
        try:
            resp = httpx.get(f"{endpoint}/openai/models",
                             params={"api-version": config.azure_api_version()},
                             headers={"api-key": config.azure_api_key() or ""}, timeout=timeout)
        except httpx.HTTPError as exc:
            return Check("LLM", "fail", f"{head}  cannot reach {where}: {type(exc).__name__}",
                         "check AZURE_OPENAI_ENDPOINT and the network")
        if resp.status_code in (401, 403):
            return Check("LLM", "fail", f"{head}  {where} refused the key ({resp.status_code})",
                         "check AZURE_OPENAI_API_KEY")
        if resp.status_code != 200:
            return Check("LLM", "warn", f"{head}  {where} answered {resp.status_code}; "
                         "the deployment was not checked")
        # The models list does not name deployments, so the deployment is not checked here.
        return Check("LLM", "ok", f"{head}  {where}",
                     "the deployment name is checked on the first call")
