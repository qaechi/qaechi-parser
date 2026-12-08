# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""qaechi-parser: evidence-first document extraction engine."""

from .schemas import Extraction, FieldSpec, FieldValue, JobRequest, LineItem, Provenance

__version__ = "2.11.0"  # x-release-please-version

__all__ = [
    "Extraction",
    "FieldSpec",
    "FieldValue",
    "JobRequest",
    "LineItem",
    "Provenance",
    "__version__",
    "parse",
]


def parse(path: str, doc_type: str, **kwargs: object) -> Extraction:
    """Parse a local file without running the server. See `pipeline.parse_file`."""
    from .pipeline import parse_file

    return parse_file(path, doc_type, **kwargs)  # type: ignore[arg-type]
