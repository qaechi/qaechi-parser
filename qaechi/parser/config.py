"""Settings from environment variables.

Only QAECHI_INTERNAL_TOKEN is required, and only for protected routes. Anything else
that is missing turns its feature off, so the service always starts and /health
can tell you what is missing.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

if load_dotenv is not None:
    load_dotenv(Path.cwd() / ".env")


class MissingConfig(RuntimeError):
    pass


def _get(name: str) -> str | None:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else None


def _flag(name: str) -> bool:
    return (_get(name) or "").lower() in ("1", "true", "on", "yes")


def _int(name: str, default: int, minimum: int = 1) -> int:
    # A typo in an env var falls back to the default instead of crashing the process.
    try:
        value = int(_get(name) or default)
    except ValueError:
        return default
    return value if value >= minimum else default


def _float(name: str, default: float, low: float, high: float) -> float:
    try:
        value = float(_get(name) or default)
    except ValueError:
        return default
    return value if low <= value <= high else default


def internal_token() -> str:
    token = _get("QAECHI_INTERNAL_TOKEN")
    if not token:
        raise MissingConfig("QAECHI_INTERNAL_TOKEN is not set. Copy .env.example to .env first.")
    return token


# Sources
def source_dir() -> str | None:
    return _get("QAECHI_SOURCE_DIR")


def source_url() -> str | None:
    return _get("QAECHI_SOURCE_URL")


def source_token() -> str | None:
    return _get("QAECHI_SOURCE_TOKEN")


def source_max_bytes() -> int:
    return _int("QAECHI_SOURCE_MAX_MB", 100) * 1024 * 1024


def pdf_password() -> str | None:
    return _get("QAECHI_PDF_PASSWORD")


# LLM
def openai_api_key() -> str | None:
    return _get("OPENAI_API_KEY")


def llm_model() -> str:
    return _get("QAECHI_LLM_MODEL") or "gpt-4o-mini"


def embedding_model() -> str:
    return _get("QAECHI_EMBEDDING_MODEL") or "text-embedding-3-small"


def embedding_dim() -> int:
    # Changing this means re-indexing everything, so it is pinned by config.
    return _int("QAECHI_EMBEDDING_DIM", 768)


def llm_timeout_seconds() -> int:
    return _int("QAECHI_LLM_TIMEOUT_SECONDS", 120)


def llm_max_retries() -> int:
    return _int("QAECHI_LLM_MAX_RETRIES", 2, minimum=0)


def llm_max_input_chars() -> int:
    return _int("QAECHI_LLM_MAX_INPUT_CHARS", 200_000)


def embed_max_chunks() -> int:
    return _int("QAECHI_EMBED_MAX_CHUNKS", 3_000)


def llm_available() -> bool:
    return openai_api_key() is not None and importlib.util.find_spec("langchain_openai") is not None


# Pipeline
def job_timeout_seconds() -> int:
    return _int("QAECHI_JOB_TIMEOUT_SECONDS", 1_800)


def retrieve_enabled() -> bool:
    return _flag("QAECHI_RETRIEVE")


def rewrite_enabled() -> bool:
    return _flag("QAECHI_REWRITE")


def retrieve_min_chars() -> int:
    return _int("QAECHI_RETRIEVE_MIN_CHARS", 12_000)


def search_min_score() -> float:
    return _float("QAECHI_SEARCH_MIN_SCORE", 0.30, 0.0, 1.0)


# Service
def plugins() -> list[str]:
    return [p.strip() for p in (_get("QAECHI_PLUGINS") or "").split(",") if p.strip()]


def api_docs_enabled() -> bool:
    return _flag("QAECHI_API_DOCS")


def memory_max_results() -> int:
    return _int("QAECHI_MEMORY_MAX_RESULTS", 1_000)
