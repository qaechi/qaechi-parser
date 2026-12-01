# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Fetch the original document.

Two backends:
  local  QAECHI_SOURCE_DIR   files under one directory
  http   QAECHI_SOURCE_URL   GET {base}/{source}, optional bearer QAECHI_SOURCE_TOKEN
                          (works with S3-style object stores such as Supabase Storage)
With neither set, jobs run in stub mode.
"""

from __future__ import annotations

import logging
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from . import config

log = logging.getLogger(__name__)


class SourceError(RuntimeError):
    pass


@dataclass(frozen=True)
class Fetched:
    path: str
    # Temporary copies are deleted when the job ends. Local files are never deleted.
    temporary: bool


def backend() -> str | None:
    if config.source_url():
        return "http"
    if config.source_dir():
        return "local"
    return None


def _clean(source: str) -> str:
    parts = PurePosixPath(source.replace("\\", "/").lstrip("/")).parts
    if not parts or any(p in ("..", "") for p in parts):
        raise SourceError(f"invalid source path: {source}")
    return "/".join(parts)


def _local(source: str) -> Fetched:
    root = Path(config.source_dir() or ".").resolve()
    path = (root / _clean(source)).resolve()
    # Resolve first, then check, so symlinks cannot escape the root.
    if not path.is_relative_to(root):
        raise SourceError(f"source is outside QAECHI_SOURCE_DIR: {source}")
    if not path.is_file():
        raise SourceError(f"source not found: {source}")
    return Fetched(str(path), temporary=False)


def _http(source: str) -> Fetched:
    try:
        import httpx
    except ModuleNotFoundError as exc:
        raise SourceError("httpx is required for QAECHI_SOURCE_URL: pip install 'qaechi-parser[parse]'") \
            from exc

    base = (config.source_url() or "").rstrip("/")
    url = f"{base}/{quote(_clean(source))}"
    headers = {}
    token = config.source_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    limit = config.source_max_bytes()
    suffix = os.path.splitext(source)[1] or ".bin"
    fd, tmp = tempfile.mkstemp(suffix=suffix, prefix="qaechi-")
    size = 0
    try:
        with os.fdopen(fd, "wb") as out, httpx.Client(timeout=120.0) as client:
            with client.stream("GET", url, headers=headers) as resp:
                if resp.status_code == 404:
                    raise SourceError(f"source not found: {source}")
                resp.raise_for_status()
                for block in resp.iter_bytes():
                    size += len(block)
                    if size > limit:
                        raise SourceError(f"source is larger than {limit // 1024 // 1024} MB")
                    out.write(block)
    except BaseException:
        os.unlink(tmp)
        raise
    log.info("fetched %s (%.1f MB)", source, size / 1024 / 1024)
    return Fetched(tmp, temporary=True)


def fetch(source: str) -> Fetched | None:
    kind = backend()
    if kind == "http":
        return _http(source)
    if kind == "local":
        return _local(source)
    return None
