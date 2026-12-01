"""Critic agent: adversarially reviews the specialists' findings before the
report is written.

Unlike the specialists, the critic is a real tool-calling agent. It plans its
own checks and calls read-only, repo-scoped tools (read a file, list changed
files, diff one file, search the repo) to verify or challenge each finding.

Guardrails:
- tools are bound to the repo under review and cannot escape it (critic_tools);
- the loop is capped at MAX_CRITIC_STEPS model turns;
- every tool call (name, args, clipped result) is recorded in state for the
  audit trail;
- the critic cannot change the verdict: it only adds notes and, at most, a
  low-severity finding. Verdicts stay rule-based (report.recommend_verdict).
"""
from __future__ import annotations

import json

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from ..llm import get_model, text_of
from ..state import Finding, ShipCheckState
from ..tools.critic_tools import make_critic_tools

MAX_CRITIC_STEPS = 6

SYSTEM_PROMPT = (
    "You are a hostile red-team critic reviewing a software release. "
    "You have read-only tools to inspect the repository under review. "
    "Plan which findings need checking, call tools to gather evidence, then "
    "answer with a short list of anything the specialists missed or over-rated, "
    "citing the file and line you checked. If nothing, say 'no objections'."
)


FINALIZE_PROMPT = (
    "Tool budget exhausted. Do not call any more tools. Using only the evidence "
    "gathered above, give your final review now."
)


def _run_tool_loop(model, tools, messages: list) -> tuple[str, list[dict]]:
    by_name = {t.name: t for t in tools}
    audit: list[dict] = []
    bound = model.bind_tools(tools)
    for _ in range(MAX_CRITIC_STEPS):
        reply = bound.invoke(messages)
        messages.append(reply)
        calls = getattr(reply, "tool_calls", None) or []
        if not calls:
            return text_of(reply.content), audit
        for call in calls:
            tool = by_name.get(call["name"])
            if tool is None:
                result = f"[guardrail] unknown tool {call['name']!r}"
            else:
                try:
                    result = str(tool.invoke(call["args"]))
                except Exception as exc:  # a bad tool call must not crash the run
                    result = f"[tool error] {exc}"
            audit.append({"tool": call["name"], "args": call["args"], "result": result[:300]})
            messages.append(ToolMessage(content=result, tool_call_id=call["id"]))

    # Step budget used up: force a final answer from the evidence gathered so far.
    messages.append(HumanMessage(content=FINALIZE_PROMPT))
    try:
        final_model = model.bind_tools(tools, tool_choice="none")
    except Exception:  # model without tool_choice support
        final_model = bound
    reply = final_model.invoke(messages)
    if getattr(reply, "tool_calls", None):
        return f"[critic stopped after {MAX_CRITIC_STEPS} steps without a conclusion]", audit
    return text_of(reply.content), audit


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

    tools = make_critic_tools(state["repo_path"], state.get("base_ref") or "HEAD~1")
    messages = [
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(
            content="Findings so far:\n" + json.dumps(findings, indent=2, default=str)
        ),
    ]
    try:
        notes, audit = _run_tool_loop(get_model("critic"), tools, messages)
    except Exception as exc:  # never let the critic break the pipeline
        notes, audit = f"[llm unavailable: {exc}]", []

    return {
        "findings": extra,
        "critic_notes": notes,
        "critic_tool_calls": audit,
        "messages": [
            AIMessage(content=f"[critic] {len(audit)} tool call(s). {notes}")
        ],
    }
