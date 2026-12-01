"""Report agent: assembles the final markdown readiness report and the
rule-based ship recommendation."""
from __future__ import annotations

from langchain_core.messages import AIMessage

from ..state import ShipCheckState


def recommend_verdict(findings: list[dict]) -> str:
    """Deterministic rule: any critical/high finding → no-ship."""
    if any(f.get("severity") in ("critical", "high") for f in findings):
        return "no-ship"
    return "ship"


def render_report(state: ShipCheckState, recommendation: str) -> str:
    findings = state.get("findings", [])
    lines = [
        "# ShipCheck release-readiness report",
        "",
        f"- **Repo:** `{state.get('repo_path', '?')}`",
        f"- **Base ref:** `{state.get('base_ref', 'HEAD~1')}`",
        f"- **Recommendation:** **{recommendation.upper()}**",
        "",
        "## Findings",
        "",
        "| Severity | Agent | Title | Evidence |",
        "|---|---|---|---|",
    ]
    if findings:
        for f in findings:
            ev = (f.get("evidence") or "").replace("|", "\\|").replace("\n", " ")[:80]
            lines.append(f"| {f['severity']} | {f['agent']} | {f['title']} | {ev} |")
    else:
        lines.append("| — | — | no findings | — |")
    lines += [
        "",
        "## Test summary",
        "",
        "```",
        (state.get("test_output", "") or "").splitlines()[-1] if state.get("test_output") else "n/a",
        "```",
        "",
        "## Critic notes",
        "",
        state.get("critic_notes", "") or "n/a",
        "",
        f"_Critic verified with {len(state.get('critic_tool_calls', []))} tool call(s)._",
        "",
    ]
    return "\n".join(lines)


def report_node(state: ShipCheckState) -> dict:
    rec = recommend_verdict(state.get("findings", []))
    report = render_report(state, rec)
    return {
        "report": report,
        "messages": [
            AIMessage(content=f"[report] assembled report; rule-based recommendation = {rec}")
        ],
    }
