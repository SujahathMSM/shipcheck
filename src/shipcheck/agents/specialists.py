"""Specialist agents, run in parallel as a subgraph.

Each specialist converts its slice of the structured evidence into Findings
(deterministic, rule-based) and adds an LLM-written narrative on top.
"""
from __future__ import annotations

import json
import re

from langchain_core.messages import AIMessage

from ..llm import review
from ..state import Finding, ShipCheckState

_SEVERITY_BY_PATTERN = {
    "Private key block": "critical",
    "AWS secret access key": "critical",
    "AWS access key ID": "high",
    "GitHub token": "high",
    "Slack token": "high",
    "Generic credential assignment": "high",
}


def security_node(state: ShipCheckState) -> dict:
    findings: list[Finding] = []
    for hit in state.get("scan_hits", []):
        if hit.get("known_example"):
            findings.append(
                {
                    "agent": "security",
                    "severity": "low",
                    "title": f"Documented example credential: {hit['pattern']}",
                    "detail": "Matches a vendor's published example key, not a live secret. No rotation needed; remove it from shipped code anyway.",
                    "evidence": hit["excerpt"],
                }
            )
            continue
        sev = _SEVERITY_BY_PATTERN.get(hit["pattern"], "medium")
        findings.append(
            {
                "agent": "security",
                "severity": sev,
                "title": f"Possible exposed secret: {hit['pattern']}",
                "detail": "A credential-like pattern was added in this diff. Rotate it and move it to a secret manager.",
                "evidence": hit["excerpt"],
            }
        )
    note = review(
        "You are a security reviewer. Diff excerpt and scan hits:\n"
        f"{json.dumps(state.get('scan_hits', []), indent=2)}\n"
        "Summarize the risk in at most 2 sentences. Answer only about the hits above; do not describe hypothetical cases."
    )
    return {
        "findings": findings,
        "messages": [AIMessage(content=f"[security] {len(findings)} finding(s). {note}")],
    }


def test_node(state: ShipCheckState) -> dict:
    failures = state.get("test_failures", [])
    out = state.get("test_output", "")
    m_pass = re.search(r"(\d+) passed", out)
    m_fail = re.search(r"(\d+) failed", out)
    passed = m_pass.group(1) if m_pass else ("0" if m_fail else "?")
    failed = m_fail.group(1) if m_fail else "0"

    findings: list[Finding] = []
    if failures:
        findings.append(
            {
                "agent": "tests",
                "severity": "high",
                "title": f"{failed} test(s) failing",
                "detail": "The test suite is red on this branch. Ship only with a fix or a documented waiver.",
                "evidence": "\n".join(failures[:10]),
            }
        )
    elif "no tests ran" in out.lower():
        findings.append(
            {
                "agent": "tests",
                "severity": "low",
                "title": "No tests detected",
                "detail": "pytest collected no tests; coverage for this change is unknown.",
                "evidence": out.splitlines()[-1] if out else "",
            }
        )
    else:
        findings.append(
            {
                "agent": "tests",
                "severity": "info",
                "title": f"All tests pass ({passed} passed)",
                "detail": "Test suite is green.",
                "evidence": out.splitlines()[-1] if out else "",
            }
        )
    note = review(
        f"You are a test analyst. pytest summary: {passed} passed, {failed} failed. "
        f"Failures: {failures[:5]}. One sentence on whether this blocks release."
    )
    return {
        "findings": findings,
        "messages": [AIMessage(content=f"[tests] passed={passed} failed={failed}. {note}")],
    }


def breaking_node(state: ShipCheckState) -> dict:
    changes = state.get("breaking_changes", [])
    findings: list[Finding] = [
        {
            "agent": "breaking",
            "severity": "medium",
            "title": "Potential breaking change",
            "detail": "Review whether downstream consumers need a migration or major-version bump.",
            "evidence": c,
        }
        for c in changes
    ]
    if not findings:
        findings.append(
            {
                "agent": "breaking",
                "severity": "info",
                "title": "No breaking changes detected",
                "detail": "No removed/renamed functions or public-surface edits found in the diff.",
                "evidence": "",
            }
        )
    note = review(
        f"You are an API-compatibility reviewer. Candidate breaking changes: {changes}. "
        "One sentence on migration risk."
    )
    return {
        "findings": findings,
        "messages": [AIMessage(content=f"[breaking] {len(changes)} candidate(s). {note}")],
    }
