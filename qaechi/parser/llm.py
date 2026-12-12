# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""LLM and embedding calls, with timeouts and input limits on every call.

The pipeline calls `structured` and never a provider client, so a new provider
(`providers/`) needs no pipeline change.

Inputs over the limit fail instead of being cut. A truncated document silently
loses its last items, which looks like a normal result.

Every call goes through `ratelimit`: the RPM/TPM limit when one is set, and backoff on 429.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypeVar

from pydantic import BaseModel

from . import config, providers, ratelimit
from .providers import Provider, embeddings

T = TypeVar("T", bound=BaseModel)


class InputTooLarge(RuntimeError):
    error_code = "source_too_large"


def check_input_chars(text: str, what: str) -> None:
    limit = config.llm_max_input_chars()
    if len(text) > limit:
        raise InputTooLarge(
            f"{what} input is {len(text):,} chars, over the {limit:,} limit "
            "(QAECHI_LLM_MAX_INPUT_CHARS). Split the document or raise the limit.")


def check_embed_count(count: int) -> None:
    limit = config.embed_max_chunks()
    if count > limit:
        raise InputTooLarge(
            f"{count:,} chunks to embed, over the {limit:,} limit (QAECHI_EMBED_MAX_CHUNKS).")


def provider() -> Provider:
    return providers.get()


def structured(schema: type[T], system: str, user: str) -> T:
    """One chat call answering with `schema`, under the rate limit, sized by the message text."""
    p = provider()
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    return ratelimit.call(lambda: p.structured(schema, messages), kind="chat",
                          model=p.model(), chars=len(system) + len(user))


def embed(texts: Sequence[str]) -> list[list[float]]:
    """Retrieval vectors from the embeddings provider, under the rate limit."""
    embedder = embeddings.get()
    return ratelimit.call(lambda: embedder.embed(texts), kind="embed",
                          model=embedder.model(), chars=sum(len(t) for t in texts))
