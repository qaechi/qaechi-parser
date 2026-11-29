"""LLM and embedding clients, with timeouts and input limits on every call.

Inputs over the limit fail instead of being cut. A truncated document silently
loses its last items, which looks like a normal result.
"""

from __future__ import annotations

from typing import Any

from . import config


class InputTooLarge(RuntimeError):
    pass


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
