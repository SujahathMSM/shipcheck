"""ShipCheck graph wiring.

Topology:

    START → ingest → specialists (subgraph: security ∥ tests ∥ breaking)
          → critic → report → human_gate → END

`graph` is the exported object referenced by langgraph.json, so the same
compiled graph runs under `langgraph dev`, the self-hosted Docker stack, and
LangGraph Cloud. The platform attaches its own checkpointer (in-memory for
dev, Postgres in the Docker/Cloud deployment), which is what makes the
human_gate interrupt resumable across processes.
"""
from __future__ import annotations

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from .agents.critic import critic_node
from .agents.gate import human_gate_node
from .agents.ingest import ingest_node
from .agents.report import report_node
from .agents.specialists import breaking_node, security_node, test_node
from .state import ShipCheckState


def _build_specialists_subgraph():
    """Parallel fan-out subgraph: one Send per specialist, implicit join at END."""
    g = StateGraph(ShipCheckState)
    g.add_node("security", security_node)
    g.add_node("tests", test_node)
    g.add_node("breaking", breaking_node)
    g.add_node("fanout", lambda state: {})
    g.add_conditional_edges(
        "fanout",
        lambda state: [
            Send("security", state),
            Send("tests", state),
            Send("breaking", state),
        ],
    )
    g.add_edge(START, "fanout")
    g.add_edge("security", END)
    g.add_edge("tests", END)
    g.add_edge("breaking", END)
    return g.compile()


def build_graph(checkpointer: BaseCheckpointSaver | None = None):
    builder = StateGraph(ShipCheckState)
    builder.add_node("ingest", ingest_node)
    builder.add_node("specialists", _build_specialists_subgraph())
    builder.add_node("critic", critic_node)
    builder.add_node("report", report_node)
    builder.add_node("human_gate", human_gate_node)

    builder.add_edge(START, "ingest")
    builder.add_edge("ingest", "specialists")
    builder.add_edge("specialists", "critic")
    builder.add_edge("critic", "report")
    builder.add_edge("report", "human_gate")
    builder.add_edge("human_gate", END)

    return builder.compile(checkpointer=checkpointer)


# Exported for langgraph.json / LangGraph Platform.
graph = build_graph()
