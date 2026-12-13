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

import time
from collections.abc import Callable, Sequence
from typing import TypeVar

from pydantic import BaseModel

from . import config, providers, ratelimit, telemetry
from .providers import Provider, embeddings

T = TypeVar("T", bound=BaseModel)
R = TypeVar("R")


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


def provider(role: str = "extract") -> Provider:
    return providers.get(role)


def structured(schema: type[T], system: str, user: str, role: str = "extract") -> T:
    """One chat call answering with `schema`, under the rate limit, sized by the message text.

    `role` picks the provider and model: `extract`, or `grade` for the groundedness grade,
    which QAECHI_GRADE_PROVIDER and QAECHI_GRADE_MODEL can send elsewhere.
    """
    p = provider(role)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    run = _measured(lambda: p.structured(schema, messages), "chat", p.name, p.model())
    return ratelimit.call(run, kind="chat", model=p.model(), chars=len(system) + len(user),
                          provider=p.name)


def embed(texts: Sequence[str]) -> list[list[float]]:
    """Retrieval vectors from the embeddings provider, under the rate limit."""
    embedder = embeddings.get()
    run = _measured(lambda: embedder.embed(texts), "embed", embedder.name, embedder.model())
    return ratelimit.call(run, kind="embed", model=embedder.model(),
                          chars=sum(len(t) for t in texts), provider=embedder.name)


def _measured(fn: Callable[[], R], call: str, provider: str, model: str) -> Callable[[], R]:
    """Time the call itself (not the waits around it) and count the tokens the server reported."""
    def run() -> R:
        started = time.monotonic()
        seconds = None
        with providers.counting() as used:
            try:
                out = fn()
                seconds = time.monotonic() - started
                return out
            finally:
                telemetry.record_llm_call(call, provider, model, seconds, used[0], used[1])

    return run
