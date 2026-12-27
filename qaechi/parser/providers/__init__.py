# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Model providers behind `llm.structured`.

A provider turns chat messages into an instance of a Pydantic schema. Rate limits,
input limits and error codes stay in `llm`, so every provider gets them the same way.

QAECHI_LLM_PROVIDER picks one: `openai` (default; any OpenAI-compatible server), `ollama`
(Ollama's own API, which can size the context per request), `anthropic` (Claude through the
Anthropic SDK) or `azure` (Azure OpenAI). QAECHI_GRADE_PROVIDER can send the groundedness
grade to another one; each role gets its own provider object.
"""

from __future__ import annotations

import contextlib
import contextvars
import logging
from collections.abc import Iterator, Sequence
from typing import Protocol, TypeVar

from pydantic import BaseModel

from .. import config
from .check import Check

T = TypeVar("T", bound=BaseModel)

log = logging.getLogger(__name__)
_warned: set[tuple[str, str]] = set()


class UnknownProvider(ValueError):
    error_code = "invalid_request"


class Provider(Protocol):
    name: str
    role: str
    # Whether the model reads the schema, field descriptions included. When it only limits the
    # form of the answer, extraction writes the fields into the prompt.
    shows_schema: bool

    def model(self) -> str:
        """Model ID sent to the provider."""

    def available(self) -> bool:
        """Whether this provider is configured and its client is installed."""

    def structured(self, schema: type[T], messages: Sequence[dict[str, str]]) -> T:
        """One call that answers with `schema`. No rate limit here; `llm` adds it."""

    def check(self, timeout: float) -> Check:
        """The `LLM` line of `doctor`. Never makes a call that is billed."""


_usage: contextvars.ContextVar[list[int] | None] = contextvars.ContextVar("qaechi_usage",
                                                                         default=None)


def report_usage(input_tokens: int, output_tokens: int = 0) -> None:
    """A provider calls this after each request with the token counts the server returned."""
    counts = _usage.get()
    if counts is not None:
        counts[0] += int(input_tokens or 0)
        counts[1] += int(output_tokens or 0)


@contextlib.contextmanager
def counting() -> Iterator[list[int]]:
    """Input and output tokens reported inside the block, summed over retries."""
    counts = [0, 0]
    token = _usage.set(counts)
    try:
        yield counts
    finally:
        _usage.reset(token)


_providers: dict[tuple[str, str], Provider] = {}


def _make(name: str, role: str) -> Provider:
    if name == "openai":
        from .openai import OpenAIProvider
        return OpenAIProvider(role)
    if name == "ollama":
        from .ollama import OllamaProvider
        return OllamaProvider(role)
    if name == "anthropic":
        from .anthropic import AnthropicProvider
        return AnthropicProvider(role)
    from .azure import AzureProvider
    return AzureProvider(role)


def get(role: str = "extract") -> Provider:
    """The provider for `extract` (QAECHI_LLM_PROVIDER) or `grade` (QAECHI_GRADE_PROVIDER)."""
    name = config.llm_provider(role)
    if name not in config.LLM_PROVIDERS:
        # A typo must not quietly send documents to the default cloud provider.
        setting = "QAECHI_GRADE_PROVIDER" if role == "grade" else "QAECHI_LLM_PROVIDER"
        if (setting, name) not in _warned:
            _warned.add((setting, name))
            log.warning("%s=%s is not one of %s; model extraction is off",
                        setting, name, ", ".join(config.LLM_PROVIDERS))
        raise UnknownProvider(
            f"{setting}={name} is not one of {', '.join(config.LLM_PROVIDERS)}")
    key = (name, role)
    if key not in _providers:
        _providers[key] = _make(name, role)
    return _providers[key]
