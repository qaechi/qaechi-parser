# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Parser plugins.

A parser reads a fixed-layout document directly and returns values with evidence.
It never calls an LLM. Register one with the decorator:

    @register("acme_invoice", doc_types={"invoice"}, extensions=(".xlsx",))
    def parse(doc: ParseInput) -> ParseOutput: ...

Plugins load from three places: built-ins, modules in QAECHI_PLUGINS, and the
`qaechi.parsers` entry point group. The most recently registered match wins,
so a plugin can override a built-in.
"""

from __future__ import annotations

import importlib
import logging
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import Any

from . import config
from .schemas import FieldSpec, FieldValue, LineItem, ParserInfo

log = logging.getLogger(__name__)


class LayoutError(ValueError):
    """The document does not look like what the parser expects. Stop rather than misread."""

    error_code = "unsupported_format"


@dataclass(frozen=True)
class ParseInput:
    path: str
    document_id: str
    doc_type: str
    period: str | None = None
    source_kind: str | None = None
    fields: tuple[FieldSpec, ...] = ()
    # Where the document was published (JobRequest.sourceUrl). Never fetched.
    source_url: str | None = None


@dataclass
class ParseOutput:
    fields: dict[str, FieldValue] = field(default_factory=dict)
    lines: list[LineItem] = field(default_factory=list)
    total: FieldValue | None = None
    notes: list[str] = field(default_factory=list)
    payload: dict[str, Any] = field(default_factory=dict)


ParserFn = Callable[[ParseInput], ParseOutput]


@dataclass(frozen=True)
class ParserSpec:
    name: str
    fn: ParserFn
    doc_types: frozenset[str]
    extensions: tuple[str, ...]
    version: str = "1"
    # Empty means any source_kind.
    source_kinds: frozenset[str] = frozenset()

    def matches(self, doc_type: str, path: str, source_kind: str | None) -> bool:
        if doc_type not in self.doc_types:
            return False
        if not path.lower().endswith(self.extensions):
            return False
        return not self.source_kinds or source_kind in self.source_kinds

    def info(self) -> ParserInfo:
        return ParserInfo(name=self.name, version=self.version, doc_types=sorted(self.doc_types),
                          extensions=list(self.extensions), source_kinds=sorted(self.source_kinds))


_registry: dict[str, ParserSpec] = {}
_loaded = False


def register(name: str, *, doc_types: set[str] | frozenset[str], extensions: tuple[str, ...],
             version: str = "1",
             source_kinds: set[str] | frozenset[str] = frozenset()) -> Callable[[ParserFn], ParserFn]:
    def wrap(fn: ParserFn) -> ParserFn:
        # Re-registering moves the parser to the end, so it takes priority.
        _registry.pop(name, None)
        _registry[name] = ParserSpec(
            name=name, fn=fn, doc_types=frozenset(doc_types),
            extensions=tuple(e.lower() for e in extensions), version=version,
            source_kinds=frozenset(source_kinds))
        return fn

    return wrap


def unregister(name: str) -> None:
    _registry.pop(name, None)


def load_plugins() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    importlib.import_module("qaechi.parser.parsers")
    modules = config.plugins()
    # Console scripts do not put the working directory on sys.path; `python -m` does.
    if modules and os.getcwd() not in sys.path:
        sys.path.insert(0, os.getcwd())
    for module in modules:
        importlib.import_module(module)
        log.info("loaded parser plugin module %s", module)
    for ep in entry_points(group="qaechi.parsers"):
        ep.load()
        log.info("loaded parser plugin %s", ep.name)


def parsers() -> list[ParserSpec]:
    load_plugins()
    return list(_registry.values())


def find(doc_type: str, path: str | None, source_kind: str | None = None) -> ParserSpec | None:
    if not path:
        return None
    for spec in reversed(parsers()):
        if spec.matches(doc_type, path, source_kind):
            return spec
    return None
