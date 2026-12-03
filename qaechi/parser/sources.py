# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Fetch the original document.

Three backends, the first one set wins:
  s3     QAECHI_SOURCE_S3    objects under s3://bucket/prefix, read with boto3 (extra `s3`).
                             QAECHI_S3_ENDPOINT_URL for MinIO and other S3-compatible stores;
                             credentials from the standard AWS chain (AWS_* variables, profile, role)
  http   QAECHI_SOURCE_URL   GET {base}/{source}, optional bearer QAECHI_SOURCE_TOKEN
                             (works with S3-style object stores such as Supabase Storage)
  local  QAECHI_SOURCE_DIR   files under one directory
With none set, jobs run in stub mode.
"""

from __future__ import annotations

import logging
import os
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from . import config

log = logging.getLogger(__name__)


class SourceError(RuntimeError):
    def __init__(self, message: str, code: str = "upstream_error") -> None:
        super().__init__(message)
        self.error_code = code  # see errors.py


@dataclass(frozen=True)
class Fetched:
    path: str
    # Temporary copies are deleted when the job ends. Local files are never deleted.
    temporary: bool


def backend() -> str | None:
    if config.source_s3():
        return "s3"
    if config.source_url():
        return "http"
    if config.source_dir():
        return "local"
    return None


def _clean(source: str) -> str:
    parts = PurePosixPath(source.replace("\\", "/").lstrip("/")).parts
    if not parts or any(p in ("..", "") for p in parts):
        raise SourceError(f"invalid source path: {source}", "invalid_request")
    return "/".join(parts)


def _local(source: str) -> Fetched:
    root = Path(config.source_dir() or ".").resolve()
    path = (root / _clean(source)).resolve()
    # Resolve first, then check, so symlinks cannot escape the root.
    if not path.is_relative_to(root):
        raise SourceError(f"source is outside QAECHI_SOURCE_DIR: {source}", "invalid_request")
    if not path.is_file():
        raise SourceError(f"source not found: {source}", "source_not_found")
    return Fetched(str(path), temporary=False)


def _http(source: str) -> Fetched:
    try:
        import httpx
    except ModuleNotFoundError as exc:
        raise SourceError("httpx is required for QAECHI_SOURCE_URL: pip install 'qaechi-parser[parse]'",
                          "internal") \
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
                    raise SourceError(f"source not found: {source}", "source_not_found")
                resp.raise_for_status()
                for block in resp.iter_bytes():
                    size += len(block)
                    if size > limit:
                        raise SourceError(f"source is larger than {limit // 1024 // 1024} MB", "source_too_large")
                    out.write(block)
    except BaseException:
        os.unlink(tmp)
        raise
    log.info("fetched %s (%.1f MB)", source, size / 1024 / 1024)
    return Fetched(tmp, temporary=True)


def _s3_location() -> tuple[str, str]:
    uri = config.source_s3() or ""
    if not uri.startswith("s3://") or not uri[5:].split("/", 1)[0]:
        raise SourceError(f"QAECHI_SOURCE_S3 must look like s3://bucket/prefix, got {uri!r}",
                          "internal")
    bucket, _, prefix = uri[5:].partition("/")
    return bucket, prefix.strip("/")


_s3_lock = threading.Lock()
_s3_clients: dict[str | None, object] = {}


def _s3_client():
    """One client per endpoint for the process; boto3 clients are thread-safe."""
    try:
        import boto3
        from botocore.config import Config
    except ModuleNotFoundError as exc:
        raise SourceError("boto3 is required for QAECHI_SOURCE_S3: pip install 'qaechi-parser[s3]'",
                          "internal") from exc
    endpoint = config.s3_endpoint_url()
    with _s3_lock:
        client = _s3_clients.get(endpoint)
        if client is None:
            client = boto3.client(
                "s3", endpoint_url=endpoint,
                # Path-style addressing works with every S3-compatible store; AWS accepts it too.
                config=Config(retries={"max_attempts": 5, "mode": "standard"},
                              s3={"addressing_style": "path" if endpoint else "auto"}))
            _s3_clients[endpoint] = client
        return client


def reset_for_tests() -> None:
    with _s3_lock:
        _s3_clients.clear()


def _s3(source: str) -> Fetched:
    bucket, prefix = _s3_location()
    key = f"{prefix}/{_clean(source)}" if prefix else _clean(source)
    client = _s3_client()
    from botocore.exceptions import ClientError

    limit = config.source_max_bytes()
    try:
        obj = client.get_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        if code in ("NoSuchKey", "404", "NotFound"):
            raise SourceError(f"source not found: {source}", "source_not_found") from exc
        raise SourceError(f"could not read source {source}: {code or exc}") from exc
    if (obj.get("ContentLength") or 0) > limit:
        obj["Body"].close()
        raise SourceError(f"source is larger than {limit // 1024 // 1024} MB", "source_too_large")

    suffix = os.path.splitext(source)[1] or ".bin"
    fd, tmp = tempfile.mkstemp(suffix=suffix, prefix="qaechi-")
    size = 0
    try:
        with os.fdopen(fd, "wb") as out:
            for block in obj["Body"].iter_chunks(chunk_size=1024 * 1024):
                size += len(block)
                if size > limit:
                    raise SourceError(f"source is larger than {limit // 1024 // 1024} MB", "source_too_large")
                out.write(block)
    except BaseException:
        obj["Body"].close()
        os.unlink(tmp)
        raise
    log.info("fetched %s (%.1f MB)", source, size / 1024 / 1024)
    return Fetched(tmp, temporary=True)


def fetch(source: str) -> Fetched | None:
    kind = backend()
    if kind == "s3":
        return _s3(source)
    if kind == "http":
        return _http(source)
    if kind == "local":
        return _local(source)
    return None
