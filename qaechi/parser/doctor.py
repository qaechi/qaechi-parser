# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""`qaechi-parser doctor`: what is set up, and what to do about what is not.

    LLM        ok    ollama  qwen3.8:27b  256K context, thinking off
    Grade      ok    anthropic  claude-sonnet-5-5  effort low
    Retrieval  off
    Masking    ok    external  grading: rrn,frn,brn,crn,card,account,passport,license,secret
    Source     ok    local
    Cache      off
    Rate       off

Exit code 2 when a line fails. No check sends a prompt or makes a billed call.
The service and the worker log the LLM line once at start; a failure does not stop them,
because a stub result is still a valid answer.
"""

from __future__ import annotations

import logging
import threading

from . import cache, config, ratelimit, sources
from .providers import UnknownProvider, embeddings, get
from .providers.check import Check

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 5.0
_LOCAL_OLLAMA = "http://localhost:11434"


def llm(timeout: float = TIMEOUT_SECONDS) -> Check:
    try:
        provider = get()
    except UnknownProvider as exc:
        return Check("LLM", "fail", str(exc),
                     f"QAECHI_LLM_PROVIDER={' or '.join(config.LLM_PROVIDERS)}")
    result = provider.check(timeout)
    if result.state == "off" and provider.name == "openai" and _local_ollama(timeout):
        return Check("LLM", "off", result.summary,
                     f"Ollama answers at {_LOCAL_OLLAMA}: set QAECHI_LLM_PROVIDER=ollama to "
                     "extract for free, with nothing leaving this machine")
    return result


def grade(timeout: float = TIMEOUT_SECONDS) -> Check | None:
    """The Grade line, only when the grade goes to another provider or model."""
    if not config.grade_separate():
        return None
    try:
        provider = get("grade")
    except UnknownProvider as exc:
        return Check("Grade", "fail", str(exc),
                     f"QAECHI_GRADE_PROVIDER={' or '.join(config.LLM_PROVIDERS)}")
    result = provider.check(timeout)
    return Check("Grade", result.state, result.summary, result.hint)


def masking(timeout: float = TIMEOUT_SECONDS) -> Check:
    """Do ID numbers leave this machine with the documents?"""
    from .pipeline import masking as m

    uses = {"extraction": "extract", "grading": "grade"}
    if config.retrieve_enabled():
        uses["embeddings"] = "embed"
    uses = {k: v for k, v in uses.items() if v == "embed" or config.llm_available(v)}
    outside = [k for k, v in uses.items() if config.external(v)]
    mode = config.mask_for_model()
    if mode == "off":
        if not outside:
            return Check("Masking", "off", "")
        return Check("Masking", "warn", f"ID numbers go out as they are ({', '.join(outside)})",
                     "QAECHI_MASK_FOR_MODEL=external covers them; "
                     f"needs {m.INSTALL}")
    problem = m.setup_error()
    if problem:
        return Check("Masking", "fail", f"{mode}  {problem[0]}", problem[1])
    covered = [k for k, v in uses.items() if m.needed(v)]
    return Check("Masking", "ok", f"{mode}  " + (
        f"{', '.join(covered)}: {','.join(config.mask_kinds())}" if covered
        else "every model is local, nothing to cover"))


def _local_ollama(timeout: float) -> bool:
    try:
        import httpx

        return httpx.get(f"{_LOCAL_OLLAMA}/api/version", timeout=min(timeout, 2.0)).status_code == 200
    except Exception:  # noqa: BLE001 - only a hint
        return False


def retrieval(timeout: float = TIMEOUT_SECONDS) -> Check:
    return embeddings.check(timeout)


def stored() -> Check:
    """Are ID numbers covered in stored quotes (QAECHI_MASK_OUTPUT)?"""
    from .pipeline import output_mask

    kinds = config.mask_output()
    if not kinds:
        return Check("Stored", "off", "quotes are stored as read; fields marked sensitive "
                     "are still covered")
    problem = output_mask.setup_error()
    if problem:
        return Check("Stored", "fail", problem[0], problem[1])
    return Check("Stored", "ok", f"quotes covered: {','.join(kinds)}")


def source() -> Check:
    backend = sources.backend()
    if backend is None:
        return Check("Source", "off", "none set; the parse command still reads local files",
                     "QAECHI_SOURCE_DIR, QAECHI_SOURCE_URL or QAECHI_SOURCE_S3 for the service")
    return Check("Source", "ok", backend)


def run(timeout: float = TIMEOUT_SECONDS) -> list[Check]:
    graded = grade(timeout)
    return [llm(timeout), *([graded] if graded else []), retrieval(timeout),
            masking(timeout), stored(), source(),
            _backend("Cache", cache.backend_name(), "QAECHI_CACHE and QAECHI_REDIS_URL"),
            _backend("Rate", ratelimit.backend_name(), "QAECHI_LLM_RPM, QAECHI_LLM_TPM and "
                     "QAECHI_REDIS_URL")]


def _backend(name: str, backend: str, settings: str) -> Check:
    if backend == "off":
        return Check(name, "off", "")
    if backend == "error":
        return Check(name, "fail", "the backend could not be set up", f"check {settings}")
    return Check(name, "ok", backend)


def render(checks: list[Check]) -> str:
    lines = []
    for c in checks:
        lines.append(f"{c.name:<10} {c.state:<5} {c.summary}".rstrip())
        if c.hint:
            lines.append(f"{'':<16} {c.hint}")
    return "\n".join(lines)


def exit_code(checks: list[Check]) -> int:
    return 2 if any(c.state == "fail" for c in checks) else 0


def log_at_start() -> None:
    """Log the LLM line, and the Retrieval line when it is on, once at start.

    On a background thread, so a slow server does not delay start. With retrieval on, a wrong
    QAECHI_EMBEDDING_DIM shows up here before the first job instead of in every job's log.
    """
    lines = []
    if not (config.llm_provider() == "openai" and config.openai_api_key() is None):
        lines.append(("model", llm))  # stub mode by choice needs no network; /health says llm: false
    if config.grade_separate():
        lines.append(("grade", lambda: grade() or Check("Grade", "off", "")))
    if config.retrieve_enabled():
        lines.append(("retrieval", retrieval))
    if not lines:
        return

    def work() -> None:
        for label, check in lines:
            try:
                c = check()
            except Exception:  # noqa: BLE001 - a check must never stop the service
                log.warning("%s check failed", label, exc_info=True)
                continue
            text = f"{label} check: {c.state} {c.summary}" + (f" ({c.hint})" if c.hint else "")
            (log.info if c.state in ("ok", "off") else log.warning)(text)

    threading.Thread(target=work, name="qaechi-doctor", daemon=True).start()
