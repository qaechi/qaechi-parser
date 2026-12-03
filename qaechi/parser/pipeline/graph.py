# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""Pipeline graph.

    fetch ─┬─ save (result cache hit, QAECHI_CACHE)
           ├─ parse ──────────────────────────────────────────────── save
           ├─ extract (stub) ─ grade ─────────────────────────────── save
           └─ load ─ chunk ─ index ─ retrieve ─ extract ─ grade ─┬─ save
                                                ▲                 └─ rewrite (once)
                                                └─────────────────────┘

With langgraph installed this compiles to a StateGraph. Without it, a small runner
walks the same nodes and edges, so a minimal install behaves the same way.
"""

from __future__ import annotations

import functools
import logging
import time
from collections.abc import Callable
from typing import Any

from .. import config, telemetry
from . import nodes
from .state import PipelineState

log = logging.getLogger(__name__)

END = "__end__"
NodeFn = Callable[[PipelineState], dict[str, Any]]


class JobTimeout(RuntimeError):
    error_code = "timeout"


NODES: dict[str, NodeFn] = {
    "fetch": nodes.fetch,
    "parse": nodes.parse,
    "load": nodes.load_pages,
    "chunk": nodes.chunk,
    "index": nodes.index,
    "retrieve": nodes.retrieve,
    "extract": nodes.extract,
    "grade": nodes.grade_node,
    "rewrite": nodes.rewrite,
    "save": nodes.save,
}
EDGES: dict[str, str] = {
    "parse": "save",
    "load": "chunk",
    "chunk": "index",
    "index": "retrieve",
    "retrieve": "extract",
    "extract": "grade",
    "rewrite": "extract",
    "save": END,
}
BRANCHES: dict[str, tuple[Callable[[PipelineState], str], tuple[str, ...]]] = {
    "fetch": (nodes.after_fetch, ("parse", "load", "extract", "save")),
    "grade": (nodes.after_grade, ("rewrite", "save")),
}
ENTRY = "fetch"
# The longest path, with one rewrite, is 11 steps.
MAX_STEPS = 20


def guarded(name: str, fn: NodeFn) -> NodeFn:
    """Check the job deadline before each step. A running step cannot be interrupted."""

    @functools.wraps(fn)
    def run(state: PipelineState) -> dict[str, Any]:
        started = state.get("started")
        limit = config.job_timeout_seconds()
        # Never drop a finished result just because the deadline passed.
        if name != "save" and started is not None and time.monotonic() - started > limit:
            raise JobTimeout(f"job exceeded {limit}s before step '{name}'")
        t0 = time.monotonic()
        with telemetry.span(f"qaechi.step.{name}", **{"qaechi.step": name,
                                                       "qaechi.route": state.get("route")}):
            out = fn(state)
        telemetry.record_step(name, out.get("route") or state.get("route"), time.monotonic() - t0)
        return out

    return run


class SequentialGraph:
    def invoke(self, state: PipelineState, config: dict[str, Any] | None = None) -> PipelineState:
        limit = int((config or {}).get("recursion_limit", MAX_STEPS))
        current = ENTRY
        for _ in range(limit):
            if current == END:
                return state
            state = {**state, **guarded(current, NODES[current])(state)}  # type: ignore[typeddict-item]
            current = BRANCHES[current][0](state) if current in BRANCHES else EDGES[current]
        raise RuntimeError(f"pipeline ran more than {limit} steps; check the edges")


def _compile_langgraph() -> Any:
    from langgraph.graph import END as LG_END
    from langgraph.graph import START, StateGraph

    builder = StateGraph(PipelineState)
    for name, fn in NODES.items():
        builder.add_node(name, guarded(name, fn))
    builder.add_edge(START, ENTRY)
    for source, target in EDGES.items():
        builder.add_edge(source, LG_END if target == END else target)
    for source, (router, targets) in BRANCHES.items():
        builder.add_conditional_edges(source, router, {t: t for t in targets})
    return builder.compile()


_compiled: Any = None


def engine() -> str:
    try:
        import langgraph  # noqa: F401
    except ImportError:
        return "sequential"
    return "langgraph"


def get_graph() -> Any:
    global _compiled
    if _compiled is None:
        _compiled = _compile_langgraph() if engine() == "langgraph" else SequentialGraph()
        log.info("pipeline engine: %s", engine())
    return _compiled


def run(state: PipelineState) -> PipelineState:
    return get_graph().invoke(state, {"recursion_limit": MAX_STEPS})
