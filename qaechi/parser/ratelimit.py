# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Token-bucket rate limit for model calls, shared by the API and every worker.

Off unless QAECHI_LLM_RPM or QAECHI_LLM_TPM is above 0. Each provider and model pair
(`openai:gpt-4o-mini`) has two buckets:

  requests  QAECHI_LLM_RPM tokens, refilled evenly over a minute, 1 per call
  tokens    QAECHI_LLM_TPM tokens, refilled evenly over a minute, the call's estimated size

A call runs once both buckets hold enough; otherwise it waits. With QAECHI_REDIS_URL the
buckets live in Redis (one atomic script per attempt), so the limit holds across every
process and host. Without it each process has its own buckets: divide the limits by the
number of processes, or set QAECHI_REDIS_URL.

When the provider still answers 429, the call backs off (exponential with jitter, at least
the provider's Retry-After) and every process sharing the buckets pauses with it.

Ollama runs on your own hardware and has no quota, so its calls skip the buckets. They are
limited to QAECHI_OLLAMA_CONCURRENCY at a time per process (default 1) instead: two large
requests at once on one GPU run out of memory instead of finishing sooner.
"""

from __future__ import annotations

import logging
import math
import random
import threading
import time
from collections.abc import Callable
from typing import Any, Protocol, TypeVar

from . import config, telemetry

log = logging.getLogger(__name__)

T = TypeVar("T")

# Tokens a response may add on top of the prompt. A rough reserve, not a cap on the output.
OUTPUT_RESERVE_TOKENS = 512
MAX_BACKOFF_SECONDS = 60.0
REDIS_PREFIX = "qaechi:llm:"


class RateLimitExceeded(RuntimeError):
    """The call waited longer than QAECHI_LLM_MAX_WAIT_SECONDS, or kept getting 429."""

    error_code = "rate_limited"


def estimate_tokens(chars: int) -> int:
    # About 3 characters per token is conservative for English and generous for CJK text.
    return math.ceil(chars / 3) + OUTPUT_RESERVE_TOKENS


class Limiter(Protocol):
    backend: str

    def try_acquire(self, model: str, tokens: int) -> float:
        """Take one request and `tokens` tokens. 0 when granted, else seconds to wait."""
        ...

    def pause(self, model: str, seconds: float) -> None:
        """Hold every call to `model` for `seconds` (after a 429)."""
        ...


class _Bucket:
    def __init__(self, per_minute: int, now: float) -> None:
        self.capacity = float(per_minute)
        self.level = float(per_minute)
        self.at = now

    def refill(self, now: float) -> None:
        self.level = min(self.capacity, self.level + (now - self.at) * self.capacity / 60.0)
        self.at = now

    def wait_for(self, amount: float) -> float:
        return 0.0 if self.level >= amount else (amount - self.level) * 60.0 / self.capacity


class LocalLimiter:
    """Buckets in this process only."""

    backend = "local"

    def __init__(self, rpm: int, tpm: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.rpm, self.tpm = rpm, tpm
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[_Bucket | None, _Bucket | None]] = {}
        self._paused: dict[str, float] = {}

    def _for(self, model: str, now: float) -> tuple[_Bucket | None, _Bucket | None]:
        if model not in self._buckets:
            self._buckets[model] = (_Bucket(self.rpm, now) if self.rpm > 0 else None,
                                    _Bucket(self.tpm, now) if self.tpm > 0 else None)
        return self._buckets[model]

    def try_acquire(self, model: str, tokens: int) -> float:
        with self._lock:
            now = self._clock()
            requests, budget = self._for(model, now)
            wait = max(0.0, self._paused.get(model, 0.0) - now)
            cost = 0.0
            if requests is not None:
                requests.refill(now)
                wait = max(wait, requests.wait_for(1.0))
            if budget is not None:
                budget.refill(now)
                # A call bigger than the whole bucket waits for a full one instead of forever.
                cost = min(float(tokens), budget.capacity)
                wait = max(wait, budget.wait_for(cost))
            if wait > 0:
                return wait
            if requests is not None:
                requests.level -= 1.0
            if budget is not None:
                budget.level -= cost
            return 0.0

    def pause(self, model: str, seconds: float) -> None:
        with self._lock:
            until = self._clock() + seconds
            self._paused[model] = max(self._paused.get(model, 0.0), until)


# KEYS: requests bucket, tokens bucket, pause flag. ARGV: rpm, tpm, tokens.
# Returns "0" when granted, else the seconds to wait (as a string: Lua numbers become integers).
_ACQUIRE = """
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
local rpm, tpm, cost = tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3])
local wait = 0
local paused = redis.call('PTTL', KEYS[3])
if paused > 0 then wait = paused / 1000 end
local function level(key, cap)
  local v = redis.call('HMGET', key, 'level', 'at')
  local lvl = tonumber(v[1]) or cap
  local at = tonumber(v[2]) or now
  return math.min(cap, lvl + math.max(0, now - at) * cap / 60)
end
local r, k
if rpm > 0 then
  r = level(KEYS[1], rpm)
  if r < 1 then wait = math.max(wait, (1 - r) * 60 / rpm) end
end
if tpm > 0 then
  cost = math.min(cost, tpm)
  k = level(KEYS[2], tpm)
  if k < cost then wait = math.max(wait, (cost - k) * 60 / tpm) end
end
if wait > 0 then return tostring(wait) end
if r then
  redis.call('HSET', KEYS[1], 'level', tostring(r - 1), 'at', tostring(now))
  redis.call('EXPIRE', KEYS[1], 120)
end
if k then
  redis.call('HSET', KEYS[2], 'level', tostring(k - cost), 'at', tostring(now))
  redis.call('EXPIRE', KEYS[2], 120)
end
return '0'
"""


class RedisLimiter:
    """Buckets in Redis, shared by every process that points at the same server."""

    backend = "redis"

    def __init__(self, client: Any, rpm: int, tpm: int) -> None:
        self.rpm, self.tpm = rpm, tpm
        self._r = client
        self._script = client.register_script(_ACQUIRE)
        self._fallback = LocalLimiter(rpm, tpm)
        self._warned = False

    def _keys(self, model: str) -> list[str]:
        base = f"{REDIS_PREFIX}{model}:"
        return [base + "requests", base + "tokens", base + "pause"]

    def try_acquire(self, model: str, tokens: int) -> float:
        try:
            out = self._script(keys=self._keys(model), args=[self.rpm, self.tpm, tokens])
        except Exception:  # noqa: BLE001 - Redis down: keep limiting, per process
            if not self._warned:
                log.warning("Redis rate limit unavailable, limiting per process", exc_info=True)
                self._warned = True
            return self._fallback.try_acquire(model, tokens)
        return float(out.decode() if isinstance(out, bytes) else out)

    def pause(self, model: str, seconds: float) -> None:
        self._fallback.pause(model, seconds)
        try:
            key = self._keys(model)[2]
            ms = max(1, int(seconds * 1000))
            # Only ever lengthen a pause another process set.
            if self._r.pttl(key) < ms:
                self._r.set(key, "1", px=ms)
        except Exception:  # noqa: BLE001
            log.warning("could not share the 429 pause through Redis", exc_info=True)


_limiter: Limiter | None = None
_limiter_conf: tuple[Any, ...] | None = None
_lock = threading.Lock()
_sleep: Callable[[float], None] = time.sleep
_clock: Callable[[], float] = time.monotonic


def set_limiter(limiter: Limiter | None) -> None:
    """Replace the limiter (tests, custom backends). None goes back to the environment."""
    global _limiter, _limiter_conf
    with _lock:
        _limiter = limiter
        _limiter_conf = ("custom",) if limiter is not None else None


def get_limiter() -> Limiter | None:
    global _limiter, _limiter_conf
    rpm, tpm = config.llm_requests_per_minute(), config.llm_tokens_per_minute()
    with _lock:
        if _limiter_conf == ("custom",):
            return _limiter
        if rpm <= 0 and tpm <= 0:
            return None
        conf = (rpm, tpm, config.redis_url())
        if _limiter is None or _limiter_conf != conf:
            if conf[2]:
                from . import redisconn

                _limiter = RedisLimiter(redisconn.client(conf[2]), rpm, tpm)
            else:
                _limiter = LocalLimiter(rpm, tpm)
            _limiter_conf = conf
        return _limiter


def backend_name() -> str:
    try:
        current = get_limiter()
    except Exception:  # noqa: BLE001
        return "error"
    return "off" if current is None else current.backend


def _is_rate_limited(exc: BaseException) -> bool:
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    return status == 429 or type(exc).__name__ == "RateLimitError"


def _retry_after(exc: BaseException) -> float:
    headers = getattr(getattr(exc, "response", None), "headers", None) or {}
    try:
        return max(0.0, float(headers.get("retry-after", 0) or 0))
    except (TypeError, ValueError):
        return 0.0


def wait_turn(kind: str, model: str, tokens: int) -> None:
    """Block until the limiter lets one call of about `tokens` tokens through."""
    limiter = get_limiter()
    if limiter is None:
        return
    limit = config.llm_max_wait_seconds()
    started = _clock()
    waited = False
    while True:
        wait = limiter.try_acquire(model, tokens)
        if wait <= 0:
            break
        spent = _clock() - started
        if spent + wait > limit:
            raise RateLimitExceeded(
                f"{kind} call to {model} would wait over {limit}s for the rate limit "
                "(QAECHI_LLM_RPM / QAECHI_LLM_TPM, QAECHI_LLM_MAX_WAIT_SECONDS)")
        waited = True
        _sleep(min(wait, 5.0))
    if waited:
        seconds = _clock() - started
        log.info("%s call to %s waited %.1fs for the rate limit", kind, model, seconds)
        telemetry.record_throttle(kind, "limit", seconds)


_slots: tuple[int, threading.BoundedSemaphore] | None = None


def _ollama_slot() -> threading.BoundedSemaphore:
    global _slots
    size = config.ollama_concurrency()
    with _lock:
        if _slots is None or _slots[0] != size:
            _slots = (size, threading.BoundedSemaphore(size))
        return _slots[1]


def _local(fn: Callable[[], T], kind: str, model: str) -> T:
    slot = _ollama_slot()
    started = _clock()
    if not slot.acquire(timeout=config.llm_max_wait_seconds()):
        raise RateLimitExceeded(
            f"{kind} call to {model} waited over {config.llm_max_wait_seconds()}s for another "
            "Ollama call to finish (QAECHI_OLLAMA_CONCURRENCY, QAECHI_LLM_MAX_WAIT_SECONDS)")
    try:
        waited = _clock() - started
        if waited >= 0.05:
            telemetry.record_throttle(kind, "concurrency", waited)
        return fn()
    finally:
        slot.release()


def call(fn: Callable[[], T], *, kind: str, model: str, chars: int,
         provider: str = "openai") -> T:
    """Run one model call under the rate limit, backing off when the provider answers 429."""
    if provider == "ollama":
        return _local(fn, kind, model)
    bucket = f"{provider}:{model}"
    tokens = estimate_tokens(chars)
    retries = config.llm_rate_limit_retries()
    attempt = 0
    while True:
        wait_turn(kind, bucket, tokens)
        try:
            return fn()
        except Exception as exc:
            if not _is_rate_limited(exc) or attempt >= retries:
                raise
            delay = min(MAX_BACKOFF_SECONDS, 2.0 ** attempt) * (0.5 + random.random() / 2)
            delay = max(delay, _retry_after(exc))
            attempt += 1
            log.warning("%s call to %s got 429, retry %d/%d in %.1fs", kind, model, attempt,
                        retries, delay)
            limiter = get_limiter()
            if limiter is not None:
                limiter.pause(bucket, delay)
            telemetry.record_throttle(kind, "429", delay)
            _sleep(delay)
