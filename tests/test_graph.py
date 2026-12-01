"""End-to-end graph tests: full run through the human gate with the fake model."""
from __future__ import annotations

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from shipcheck.graph import build_graph


def _run(repo: str, base: str, decision: str) -> dict:
    g = build_graph(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": f"t-{repo}-{decision}"}}
    state = g.invoke({"repo_path": repo, "base_ref": base}, config=cfg)
    assert "__interrupt__" in state, "graph should pause at the human gate"
    interrupt_value = state["__interrupt__"][0].value
    assert interrupt_value["type"] == "ship-approval"
    state = g.invoke(Command(resume={"decision": decision}), config=cfg)
    return {"final": state, "recommendation": interrupt_value["recommendation"]}


def test_dirty_repo_recommends_no_ship(dirty_repo):
    result = _run(dirty_repo, "HEAD~1", "no-ship")
    assert result["recommendation"] == "no-ship"
    assert result["final"]["verdict"] == "no-ship"
    severities = {f["severity"] for f in result["final"]["findings"]}
    assert {"critical", "high"} & severities  # secret + failing tests
    agents = {f["agent"] for f in result["final"]["findings"]}
    assert {"security", "tests"} <= agents
    assert "# ShipCheck" in result["final"]["report"]
    assert result["final"]["critic_notes"]


def test_clean_repo_can_ship(clean_repo):
    result = _run(clean_repo, "HEAD~1", "ship")
    assert result["recommendation"] == "ship"
    assert result["final"]["verdict"] == "ship"
    assert result["final"]["human_decision"] == "ship"
    assert not any(
        f["severity"] in ("critical", "high") for f in result["final"]["findings"]
    )


def test_human_can_override_recommendation(clean_repo):
    result = _run(clean_repo, "HEAD~1", "no-ship")
    assert result["recommendation"] == "ship"  # rule says ship...
    assert result["final"]["verdict"] == "no-ship"  # ...human overrides


def test_state_checkpointed_across_invoke(clean_repo):
    """Two separate invoke calls on the same thread = checkpoint/resume works."""
    g = build_graph(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "resume-check"}}
    g.invoke({"repo_path": clean_repo, "base_ref": "HEAD~1"}, config=cfg)
    state = g.get_state(cfg)
    assert state.next == ("human_gate",)  # paused exactly at the gate
    final = g.invoke(Command(resume={"decision": "ship"}), config=cfg)
    assert final["verdict"] == "ship"


def test_missing_repo_path_gives_clear_error():
    import pytest

    g = build_graph(checkpointer=InMemorySaver())
    with pytest.raises(ValueError, match="repo_path is required"):
        g.invoke({}, config={"configurable": {"thread_id": "no-input"}})


def test_known_example_key_is_low_severity():
    from shipcheck.agents.specialists import security_node

    out = security_node({"scan_hits": [
        {"pattern": "AWS access key ID", "line_no": 1, "excerpt": "+K = 'AKIAIOSFODNN7EXAMPLE'", "known_example": True},
        {"pattern": "AWS access key ID", "line_no": 2, "excerpt": "+K = 'AKIA1234567890ABCDEF'", "known_example": False},
    ]})
    assert [f["severity"] for f in out["findings"]] == ["low", "high"]
