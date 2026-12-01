"""Shared state for the ShipCheck multi-agent graph.

Every agent node reads from and writes to this single state object. List
fields use concat reducers so parallel specialist agents can each contribute
without clobbering each other.
"""
from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph import add_messages


class Finding(TypedDict):
    agent: str
    severity: Literal["critical", "high", "medium", "low", "info"]
    title: str
    detail: str
    evidence: str


def _concat(a: list | None, b: list | None) -> list:
    return (a or []) + (b or [])


class ShipCheckState(TypedDict, total=False):
    # ---- inputs (set by the client when starting a run) ----
    repo_path: str
    base_ref: str

    # ---- raw evidence collected by the ingest agent ----
    diff: str
    commit_log: str
    test_output: str

    # ---- structured evidence (deterministic tool output) ----
    scan_hits: Annotated[list[dict[str, Any]], _concat]
    test_failures: Annotated[list[str], _concat]
    breaking_changes: Annotated[list[str], _concat]

    # ---- agent outputs ----
    findings: Annotated[list[Finding], _concat]
    critic_notes: str
    critic_tool_calls: Annotated[list[dict[str, Any]], _concat]  # audit trail
    report: str
    verdict: Literal["ship", "no-ship"]
    human_decision: str
    messages: Annotated[list[AnyMessage], add_messages]
