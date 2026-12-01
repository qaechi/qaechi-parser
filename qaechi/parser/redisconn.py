# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""One Redis client per process, shared by the result cache and the LLM rate limit.

    pip install "qaechi-parser[redis]"
    QAECHI_REDIS_URL=redis://redis:6379/0      (rediss:// for TLS)

Works with Redis 7+, Valkey and managed services such as Amazon ElastiCache or Upstash.
"""

from __future__ import annotations

import threading
from typing import Any

from . import config

_lock = threading.Lock()
_clients: dict[str, Any] = {}


def client(url: str | None = None) -> Any:
    url = url or config.redis_url()
    if not url:
        raise RuntimeError("QAECHI_REDIS_URL is not set")
    with _lock:
        existing = _clients.get(url)
        if existing is not None:
            return existing
        try:
            import redis
        except ImportError as exc:
            raise RuntimeError("QAECHI_REDIS_URL needs the redis extra: "
                               "pip install 'qaechi-parser[redis]'") from exc
        made = redis.Redis.from_url(url, socket_timeout=5, socket_connect_timeout=5,
                                    health_check_interval=30)
        _clients[url] = made
        return made


def set_client(url: str, value: Any | None) -> None:
    """Use a given client for a URL (tests), or None to forget it."""
    with _lock:
        if value is None:
            _clients.pop(url, None)
        else:
            _clients[url] = value
