# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Model providers behind `llm.structured`.

A provider turns chat messages into an instance of a Pydantic schema. Rate limits,
input limits and error codes stay in `llm`, so every provider gets them the same way.

QAECHI_LLM_PROVIDER picks one: `openai` (default; any OpenAI-compatible server) or
`ollama` (Ollama's own API, which can size the context per request).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Protocol, TypeVar

from pydantic import BaseModel

from .. import config
from .check import Check

T = TypeVar("T", bound=BaseModel)

log = logging.getLogger(__name__)
_warned: set[str] = set()


class UnknownProvider(ValueError):
    error_code = "invalid_request"


class Provider(Protocol):
    name: str

    def model(self) -> str:
        """Model ID sent to the provider."""

    def available(self) -> bool:
        """Whether this provider is configured and its client is installed."""

    def structured(self, schema: type[T], messages: Sequence[dict[str, str]]) -> T:
        """One call that answers with `schema`. No rate limit here; `llm` adds it."""

    def check(self, timeout: float) -> Check:
        """The `LLM` line of `doctor`. Never makes a call that is billed."""


def get() -> Provider:
    name = config.llm_provider()
    if name == "openai":
        from .openai import PROVIDER
    elif name == "ollama":
        from .ollama import PROVIDER
    else:
        # A typo must not quietly send documents to the default cloud provider.
        if name not in _warned:
            _warned.add(name)
            log.warning("QAECHI_LLM_PROVIDER=%s is not one of %s; model extraction is off",
                        name, ", ".join(config.LLM_PROVIDERS))
        raise UnknownProvider(
            f"QAECHI_LLM_PROVIDER={name} is not one of {', '.join(config.LLM_PROVIDERS)}")
    return PROVIDER
