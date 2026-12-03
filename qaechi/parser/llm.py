# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""LLM and embedding clients, with timeouts and input limits on every call.

Inputs over the limit fail instead of being cut. A truncated document silently
loses its last items, which looks like a normal result.

Every call goes through `ratelimit`: the RPM/TPM limit when one is set, and backoff on 429.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from . import config, ratelimit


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


def chat_model() -> Any:
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=config.llm_model(),
        temperature=0,
        timeout=config.llm_timeout_seconds(),
        max_retries=config.llm_max_retries(),
    )


def embeddings_model() -> Any:
    # Indexing and querying must share one model and dimension.
    from langchain_openai import OpenAIEmbeddings

    return OpenAIEmbeddings(
        model=config.embedding_model(),
        dimensions=config.embedding_dim(),
        timeout=config.llm_timeout_seconds(),
        max_retries=config.llm_max_retries(),
    )


def invoke_chat(runnable: Any, messages: Sequence[dict[str, str]]) -> Any:
    """`runnable.invoke(messages)` under the rate limit, sized by the message text."""
    chars = sum(len(m.get("content") or "") for m in messages)
    return ratelimit.call(lambda: runnable.invoke(list(messages)), kind="chat",
                          model=config.llm_model(), chars=chars)


def embed_documents(texts: Sequence[str]) -> list[list[float]]:
    model = embeddings_model()
    return ratelimit.call(lambda: model.embed_documents(list(texts)), kind="embed",
                          model=config.embedding_model(), chars=sum(len(t) for t in texts))


def embed_query(text: str) -> list[float]:
    model = embeddings_model()
    return ratelimit.call(lambda: model.embed_query(text), kind="embed",
                          model=config.embedding_model(), chars=len(text))
