# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Model providers behind `llm.structured`.

A provider turns chat messages into an instance of a Pydantic schema. Rate limits,
input limits and error codes stay in `llm`, so every provider gets them the same way.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class Provider(Protocol):
    name: str

    def model(self) -> str:
        """Model ID sent to the provider."""

    def available(self) -> bool:
        """Whether this provider is configured and its client is installed."""

    def structured(self, schema: type[T], messages: Sequence[dict[str, str]]) -> T:
        """One call that answers with `schema`. No rate limit here; `llm` adds it."""


def get() -> Provider:
    from .openai import PROVIDER

    return PROVIDER
