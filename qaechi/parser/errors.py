# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Machine-readable failure codes for failed jobs (`errorCode` in job status and result events).

The `error` text is for people and may change between releases; `errorCode` is for programs,
such as a batch coordinator deciding whether a retry can help:

  source_not_found    the source does not exist                          retry will not help
  source_too_large    over QAECHI_SOURCE_MAX_MB or the model input limits retry will not help
  unsupported_format  no reader or parser for this file, or it is encrypted retry will not help
  invalid_request     the request itself is wrong (bad path, nothing to extract)
  timeout             the job ran past QAECHI_JOB_TIMEOUT_SECONDS        may help
  rate_limited        the model provider kept refusing calls             may help later
  upstream_error      a source store or model provider failed            may help
  max_attempts        the job was delivered too many times and given up
  internal            anything else

The list can grow in a MINOR release, so readers treat an unknown code as `internal`.
An exception chooses its code with an `error_code` attribute; otherwise it is classified here.
"""

from __future__ import annotations

ERROR_CODES = ("source_not_found", "source_too_large", "unsupported_format", "invalid_request",
               "timeout", "rate_limited", "upstream_error", "max_attempts", "internal")

# Exceptions raised by these libraries are failures of a remote service (source store, model API).
_UPSTREAM_PACKAGES = {"httpx", "httpx2", "httpcore", "openai", "anthropic", "botocore", "boto3",
                      "s3transfer", "urllib3", "requests", "langchain_core", "langchain_openai"}


class UnsupportedFormat(ValueError):
    """No reader for this file, or it cannot be opened (for example an encrypted PDF)."""

    error_code = "unsupported_format"


class InvalidRequest(ValueError):
    """The job request cannot be run as given."""

    error_code = "invalid_request"


def error_code(exc: BaseException) -> str:
    """The code for a failed job, from the exception or the exceptions it was raised from."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        code = getattr(current, "error_code", None)
        if isinstance(code, str) and code:
            return code
        for cls in type(current).__mro__:
            if cls.__name__ == "RateLimitError":  # openai and other SDKs: HTTP 429 after retries
                return "rate_limited"
        if type(current).__module__.split(".", 1)[0] in _UPSTREAM_PACKAGES:
            return "upstream_error"
        current = current.__cause__ or current.__context__
    return "internal"
