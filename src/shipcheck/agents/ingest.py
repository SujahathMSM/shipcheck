"""Ingest agent: collects all raw + structured evidence from the target repo."""
from __future__ import annotations

from langchain_core.messages import AIMessage

from ..state import ShipCheckState
from ..tools.repo_tools import collect_repo_evidence


def ingest_node(state: ShipCheckState) -> dict:
    repo = state.get("repo_path")
    if not repo:
        raise ValueError("repo_path is required, e.g. {'repo_path': 'fixtures/repo-dirty', 'base_ref': 'HEAD~1'}")
    base = state.get("base_ref") or "HEAD~1"
    ev = collect_repo_evidence(repo, base)
    return {
        "diff": ev["diff"],
        "commit_log": ev["commit_log"],
        "test_output": ev["test_output"],
        "scan_hits": ev["scan_hits"],
        "test_failures": ev["test_failures"],
        "breaking_changes": ev["breaking_changes"],
        "messages": [
            AIMessage(
                content=(
                    f"[ingest] {repo} @ {base}: {ev['changed_files']} file(s) changed, "
                    f"{len(ev['scan_hits'])} secret-scan hit(s), "
                    f"{len(ev['test_failures'])} test failure(s), "
                    f"{len(ev['breaking_changes'])} potential breaking change(s)"
                )
            )
        ],
    }
