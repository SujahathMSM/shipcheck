"""Critic agent: adversarially reviews the specialists' findings before the
report is written. Catches false negatives (e.g. empty evidence) and records
its notes for the audit trail."""
from __future__ import annotations

import json

from langchain_core.messages import AIMessage

from ..llm import review
from ..state import Finding, ShipCheckState


def critic_node(state: ShipCheckState) -> dict:
    findings = state.get("findings", [])
    extra: list[Finding] = []
    if not findings:
        extra.append(
            {
                "agent": "critic",
                "severity": "low",
                "title": "No findings from any specialist",
                "detail": "Evidence may not have been collected. Verify ingest ran against the right repo/ref.",
                "evidence": f"diff length={len(state.get('diff', ''))}",
            }
        )
    notes = review(
        "You are a hostile red-team critic reviewing a release. Findings so far:\n"
        f"{json.dumps(findings, indent=2, default=str)}\n"
        "List anything the specialists missed or over-rated. Be specific. If nothing, say 'no objections'."
    )
    return {
        "findings": extra,
        "critic_notes": notes,
        "messages": [AIMessage(content=f"[critic] {notes}")],
    }
