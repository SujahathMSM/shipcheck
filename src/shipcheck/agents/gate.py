"""Human-in-the-loop gate.

Uses langgraph.types.interrupt: the run pauses here (checkpointed), the
client shows the recommendation + report, and resumes with a decision.
The human may override the rule-based recommendation in either direction.
"""
from __future__ import annotations

from langchain_core.messages import AIMessage
from langgraph.types import interrupt

from ..agents.report import recommend_verdict
from ..state import ShipCheckState


def human_gate_node(state: ShipCheckState) -> dict:
    rec = recommend_verdict(state.get("findings", []))
    payload = interrupt(
        {
            "type": "ship-approval",
            "recommendation": rec,
            "findings": state.get("findings", []),
            "report": state.get("report", ""),
        }
    )
    decision = payload.get("decision") if isinstance(payload, dict) else None
    final = decision if decision in ("ship", "no-ship") else rec
    return {
        "verdict": final,
        "human_decision": final,
        "messages": [
            AIMessage(
                content=f"[gate] recommendation={rec}, human_decision={final} → verdict={final}"
            )
        ],
    }
