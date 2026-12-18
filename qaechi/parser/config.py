# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Settings from environment variables.

Only QAECHI_INTERNAL_TOKEN is required, and only for protected routes. Anything else
that is missing turns its feature off, so the service always starts and /health
can tell you what is missing.
"""

from __future__ import annotations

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


def source_s3() -> str | None:
    """s3://bucket or s3://bucket/prefix. Credentials come from the standard AWS chain."""
    return _get("QAECHI_SOURCE_S3")


def s3_endpoint_url() -> str | None:
    """For S3-compatible stores (MinIO, Supabase Storage, Cloudflare R2). Unset for AWS S3."""
    return _get("QAECHI_S3_ENDPOINT_URL")


def source_max_bytes() -> int:
    return _int("QAECHI_SOURCE_MAX_MB", 100) * 1024 * 1024


def pdf_password() -> str | None:
    return _get("QAECHI_PDF_PASSWORD")


def pdf_engine() -> str:
    """auto, pdfplumber or pymupdf. A typo falls back to auto, like the other settings."""
    value = (_get("QAECHI_PDF_ENGINE") or "auto").lower()
    return value if value in ("auto", "pdfplumber", "pymupdf") else "auto"


def html_main() -> str:
    """auto (leave out navigation, banners and page chrome) or off (read the whole page)."""
    value = (_get("QAECHI_HTML_MAIN") or "auto").lower()
    return value if value in ("auto", "off") else "auto"


def hidden_text() -> str:
    """drop (default), report or keep: what happens to text no one can see (hidden.py).
    A typo means drop, the safe side."""
    value = (_get("QAECHI_HIDDEN_TEXT") or "drop").lower()
    return value if value in ("drop", "report", "keep") else "drop"


def instruction_check() -> bool:
    """Look for visible text that addresses the model (instructions.py). On unless off."""
    return (_get("QAECHI_INSTRUCTION_CHECK") or "on").lower() not in ("0", "false", "off", "no")


MASK_KINDS = ("rrn", "frn", "brn", "crn", "card", "account", "passport", "license", "secret")


def mask_for_model() -> str:
    """off (default), external or always: swap ID numbers for placeholders before a model call
    (masking.py). `external` leaves local servers alone. A typo means always, the safe side."""
    value = (_get("QAECHI_MASK_FOR_MODEL") or "off").lower()
    if value in ("off", "0", "false", "no"):
        return "off"
    return value if value == "external" else "always"


def mask_kinds() -> tuple[str, ...]:
    """What QAECHI_MASK_FOR_MODEL covers. Phone numbers and email addresses are left out by
    default, because the contact person of a document is often a field to extract."""
    value = _get("QAECHI_MASK_KINDS")
    if value is None:
        return MASK_KINDS
    return tuple(k.strip().lower() for k in value.split(",") if k.strip())


def mask_output() -> tuple[str, ...]:
    """Kinds of ID numbers covered in stored quotes (output_mask.py). Empty (the default) or
    off: none. `default` means the QAECHI_MASK_KINDS default list."""
    value = (_get("QAECHI_MASK_OUTPUT") or "").strip().lower()
    if value in ("", "off", "0", "false", "no"):
        return ()
    kinds = [k.strip() for k in value.split(",") if k.strip()]
    return tuple(dict.fromkeys(k for part in kinds
                               for k in (MASK_KINDS if part == "default" else (part,))))


# OCR for scanned PDF pages and image files. Off unless QAECHI_OCR=tesseract.
OCR_ENGINES = ("off", "tesseract")


def ocr_engine() -> str:
    """off (scanned pages stay empty, images are refused) or tesseract. A typo means off."""
    value = (_get("QAECHI_OCR") or "off").lower()
    return value if value in OCR_ENGINES else "off"


def ocr_lang() -> str:
    """Tesseract languages, `+` joined. Only letters, digits, `_` and `+` are passed on."""
    value = _get("QAECHI_OCR_LANG") or "kor+eng"
    ok = all(part and all(c.isalnum() or c == "_" for c in part) for part in value.split("+"))
    return value if ok else "kor+eng"


def ocr_max_pages() -> int:
    """Pages read by OCR per document. The rest stay empty and a note says which."""
    return _int("QAECHI_OCR_MAX_PAGES", 50)


def ocr_dpi() -> int:
    """Resolution for rendering a PDF page before OCR. 150 to 600."""
    value = _int("QAECHI_OCR_DPI", 300)
    return value if 150 <= value <= 600 else 300


def ocr_page_timeout_seconds() -> int:
    """Time limit for one page in the OCR engine. A page over it stays empty with a note."""
    return _int("QAECHI_OCR_PAGE_TIMEOUT_SECONDS", 60)


# LLM
def openai_api_key() -> str | None:
    return _get("OPENAI_API_KEY")


def openai_base_url() -> str:
    # The OpenAI SDK reads the same variable; this copy is for `doctor`.
    return (_get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")


LLM_PROVIDERS = ("openai", "ollama", "anthropic", "azure")
_DEFAULT_MODELS = {"openai": "gpt-4o-mini", "ollama": "qwen3.8:27b", "anthropic": "claude-opus-5-5"}
# What a model call is for. `grade` can go to another provider or model than `extract`
# (QAECHI_GRADE_PROVIDER, QAECHI_GRADE_MODEL); everything else uses the `extract` settings.
LLM_ROLES = ("extract", "grade")
LLM_EFFORTS = ("low", "medium", "high", "xhigh", "max")


def llm_provider(role: str = "extract") -> str:
    """`openai` (any OpenAI-compatible server), `ollama`, `anthropic` (Claude) or `azure`."""
    if role == "grade" and _get("QAECHI_GRADE_PROVIDER"):
        return (_get("QAECHI_GRADE_PROVIDER") or "").lower()
    return (_get("QAECHI_LLM_PROVIDER") or "openai").lower()


def llm_model(role: str = "extract") -> str:
    """The model ID, or for `azure` the deployment name.

    The grade model is QAECHI_GRADE_MODEL. Unset, it is QAECHI_LLM_MODEL when grading uses
    the same provider, and the grade provider's default model when it uses another one.
    """
    if role == "grade":
        if _get("QAECHI_GRADE_MODEL"):
            return _get("QAECHI_GRADE_MODEL") or ""
        if llm_provider("grade") != llm_provider():
            return _DEFAULT_MODELS.get(llm_provider("grade"), "gpt-4o-mini")
    return _get("QAECHI_LLM_MODEL") or _DEFAULT_MODELS.get(llm_provider(), "gpt-4o-mini")


def grade_separate() -> bool:
    """Whether grading goes to another provider or model than extraction."""
    return (llm_provider("grade"), llm_model("grade")) != (llm_provider(), llm_model())


def llm_think() -> str:
    """Reasoning for models that support it: off (default), on, or a level such as low or high."""
    return (_get("QAECHI_LLM_THINK") or "off").lower()


def llm_effort() -> str:
    """How hard Claude thinks before it answers (`anthropic` only). Unknown values fall back to low."""
    value = (_get("QAECHI_LLM_EFFORT") or "low").lower()
    return value if value in LLM_EFFORTS else "low"


def llm_max_tokens() -> int:
    """Longest answer Claude may write (`anthropic` only). An answer cut at this limit fails."""
    return _int("QAECHI_LLM_MAX_TOKENS", 16_000)


def anthropic_base_url() -> str | None:
    return _get("ANTHROPIC_BASE_URL")


def azure_endpoint() -> str | None:
    return _get("AZURE_OPENAI_ENDPOINT")


def azure_api_key() -> str | None:
    return _get("AZURE_OPENAI_API_KEY")


def azure_api_version() -> str | None:
    return _get("OPENAI_API_VERSION")


def ollama_url() -> str:
    return (_get("QAECHI_OLLAMA_URL") or "http://localhost:11434").rstrip("/")


def ollama_max_ctx() -> int:
    """Upper bound on the context Ollama is asked for. 0 means the model's own maximum.

    A large context takes GPU memory up front, so a small machine sets this to stay in memory.
    """
    return _int("QAECHI_OLLAMA_MAX_CTX", 0, minimum=0)


def ollama_concurrency() -> int:
    """Calls one process sends to Ollama at a time. One GPU runs out of memory before it gets faster."""
    return max(1, _int("QAECHI_OLLAMA_CONCURRENCY", 1))


def public_endpoint(url: str | None) -> str | None:
    """scheme://host[:port]/path of a server address, without user, password or query."""
    if not url:
        return None
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host += f":{parts.port}"
    return f"{parts.scheme}://{host}{parts.path.rstrip('/')}"


def is_local(url: str) -> bool:
    """Is this server on this machine or a private network, judged by its address alone?

    No DNS lookup: a public-looking name counts as external even if it resolves to a private
    address. A bare name (`ollama` in a compose file) can only be a local one.
    """
    import ipaddress
    from urllib.parse import urlsplit

    try:
        host = (urlsplit(url).hostname or "").rstrip(".").lower()
    except ValueError:
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if host == "" or host.isdigit():  # http://134744072 is 8.8.8.8
            return False
        return "." not in host or host.endswith((".localhost", ".internal", ".local"))
    return ip.is_loopback or ip.is_private


def external(destination: str) -> bool:
    """Does a call for `extract`, `grade` or `embed` leave this machine and its private network?"""
    if destination == "embed":
        provider, own = embedding_provider(), embedding_base_url()
    else:
        provider, own = llm_provider(destination), None
        if provider == "ollama" and llm_model(destination).endswith(("-cloud", ":cloud")):
            return True  # Ollama passes these models on to ollama.com, whatever its own address
    if own:
        urls = [own]
    elif provider == "ollama":
        urls = [ollama_url()]
    elif provider == "anthropic":
        urls = [anthropic_base_url()]
    elif provider == "azure":
        urls = [azure_endpoint()]
    else:
        # langchain-openai also reads the older OPENAI_API_BASE.
        urls = [_get("OPENAI_BASE_URL"), _get("OPENAI_API_BASE")]
    known = [u for u in urls if u]
    # No address means the provider's public API.
    return not known or not all(is_local(u) for u in known)


def llm_endpoint(role: str = "extract") -> str | None:
    """The chat server, or None for the provider's default public API."""
    provider = llm_provider(role)
    if provider == "ollama":
        return public_endpoint(ollama_url())
    if provider == "anthropic":
        return public_endpoint(anthropic_base_url())
    if provider == "azure":
        return public_endpoint(azure_endpoint())
    return public_endpoint(_get("OPENAI_BASE_URL"))


def embedding_endpoint() -> str | None:
    """The embeddings server, or None for the default OpenAI API."""
    if embedding_provider() == "ollama":
        return public_endpoint(embedding_base_url() or ollama_url())
    return public_endpoint(embedding_base_url() or _get("OPENAI_BASE_URL"))


def ollama_keep_alive() -> str:
    """How long Ollama keeps the model loaded after a call. Longer saves reloads in batches."""
    return _get("QAECHI_OLLAMA_KEEP_ALIVE") or "10m"


EMBEDDING_PROVIDERS = ("openai", "ollama")
_DEFAULT_EMBEDDINGS = {"openai": ("text-embedding-3-small", 768), "ollama": ("bge-m3", 1024)}


def embedding_provider() -> str:
    """Where chunks go to be embedded for retrieval: `openai` (default) or `ollama`."""
    return (_get("QAECHI_EMBEDDING_PROVIDER") or "openai").lower()


def embedding_provider_set() -> bool:
    return _get("QAECHI_EMBEDDING_PROVIDER") is not None


def embedding_base_url() -> str | None:
    """Embeddings server. Unset: OPENAI_BASE_URL for `openai`, QAECHI_OLLAMA_URL for `ollama`."""
    url = _get("QAECHI_EMBEDDING_BASE_URL")
    return url.rstrip("/") if url else None


def embedding_api_key() -> str | None:
    return _get("QAECHI_EMBEDDING_API_KEY") or openai_api_key()


def embedding_model() -> str:
    default = _DEFAULT_EMBEDDINGS.get(embedding_provider(), _DEFAULT_EMBEDDINGS["openai"])[0]
    return _get("QAECHI_EMBEDDING_MODEL") or default


def embedding_dim_set() -> bool:
    return _get("QAECHI_EMBEDDING_DIM") is not None


def embedding_dim() -> int:
    # Changing this means re-indexing everything, so it is pinned by config.
    default = _DEFAULT_EMBEDDINGS.get(embedding_provider(), _DEFAULT_EMBEDDINGS["openai"])[1]
    return _int("QAECHI_EMBEDDING_DIM", default)


def llm_timeout_seconds() -> int:
    return _int("QAECHI_LLM_TIMEOUT_SECONDS", 120)


def llm_max_retries() -> int:
    return _int("QAECHI_LLM_MAX_RETRIES", 2, minimum=0)


def llm_max_input_chars() -> int:
    return _int("QAECHI_LLM_MAX_INPUT_CHARS", 200_000)


def embed_max_chunks() -> int:
    return _int("QAECHI_EMBED_MAX_CHUNKS", 3_000)


def llm_available(role: str = "extract") -> bool:
    from .providers import UnknownProvider, get

    try:
        return get(role).available()
    except UnknownProvider:
        return False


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


# Storage
def database_url() -> str | None:
    # postgresql://user:pass@host:5432/db. Unset keeps the in-memory store (one process only).
    return _get("QAECHI_DATABASE_URL")


def database_pool_size() -> int:
    return _int("QAECHI_DATABASE_POOL_SIZE", 5)


# Queue (Kafka). QAECHI_QUEUE=kafka makes POST /jobs publish instead of running in-process.
def queue_mode() -> str:
    return "kafka" if (_get("QAECHI_QUEUE") or "").lower() == "kafka" else "inline"


def kafka_bootstrap_servers() -> str | None:
    return _get("QAECHI_KAFKA_BOOTSTRAP_SERVERS")


def kafka_topic_jobs() -> str:
    return _get("QAECHI_KAFKA_TOPIC_JOBS") or "qaechi.parse.jobs"


def kafka_topic_results() -> str:
    return _get("QAECHI_KAFKA_TOPIC_RESULTS") or "qaechi.parse.results"


def kafka_topic_dlq() -> str:
    return _get("QAECHI_KAFKA_TOPIC_DLQ") or "qaechi.parse.jobs.dlq"


def kafka_group_id() -> str:
    return _get("QAECHI_KAFKA_GROUP_ID") or "qaechi-parser-worker"


KAFKA_CONF_PREFIX = "QAECHI_KAFKA_CONF_"


def kafka_conf() -> dict[str, str]:
    """Extra librdkafka settings: QAECHI_KAFKA_CONF_SECURITY_PROTOCOL=SASL_SSL becomes
    security.protocol=SASL_SSL. This is how SASL, TLS and AWS MSK settings get in."""
    conf: dict[str, str] = {}
    for name, value in os.environ.items():
        if name.startswith(KAFKA_CONF_PREFIX) and value.strip():
            key = name[len(KAFKA_CONF_PREFIX):].lower().replace("_", ".")
            conf[key] = value.strip()
    return conf


def worker_processes() -> int:
    return _int("QAECHI_WORKER_PROCESSES", 1)


def worker_max_attempts() -> int:
    # Deliveries of the same job before it is marked failed (a crash mid-job redelivers it).
    return _int("QAECHI_WORKER_MAX_ATTEMPTS", 3)


def health_port() -> int | None:
    # The worker's optional health port (health.py). Off when unset.
    port = _int("QAECHI_HEALTH_PORT", 0)
    return port if 0 < port < 65536 else None


def health_host() -> str:
    return _get("QAECHI_HEALTH_HOST") or "0.0.0.0"


# Redis: shared result cache and LLM rate limit across the API and every worker.
def redis_url() -> str | None:
    # redis://host:6379/0 or rediss:// for TLS. Needs the [redis] extra.
    return _get("QAECHI_REDIS_URL")


# Result cache. Off by default: a cached result is reused for the same file and request.
def cache_enabled() -> bool:
    return _flag("QAECHI_CACHE")


def cache_ttl_seconds() -> int:
    return _int("QAECHI_CACHE_TTL_SECONDS", 86_400)


def cache_max_entries() -> int:
    # In-process cache only (no Redis and a store without a cache table).
    return _int("QAECHI_CACHE_MAX_ENTRIES", 1_000)


# LLM rate limit, per model. 0 turns a limit off.
def llm_requests_per_minute() -> int:
    return _int("QAECHI_LLM_RPM", 0, minimum=0)


def llm_tokens_per_minute() -> int:
    return _int("QAECHI_LLM_TPM", 0, minimum=0)


def llm_max_wait_seconds() -> int:
    # Longest a call waits for the rate limit before the job fails.
    return _int("QAECHI_LLM_MAX_WAIT_SECONDS", 300)


def llm_rate_limit_retries() -> int:
    # Extra attempts after the provider answers 429, with exponential backoff.
    return _int("QAECHI_LLM_RATE_LIMIT_RETRIES", 4, minimum=0)
