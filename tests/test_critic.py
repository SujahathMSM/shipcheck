"""Critic agent: tool-calling loop, guardrails, audit trail, model routing."""
from __future__ import annotations

from typing import Any, Sequence

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from shipcheck.agents import critic as critic_mod
from shipcheck.llm import model_name_for
from shipcheck.tools.critic_tools import make_critic_tools


class ScriptedModel(BaseChatModel):
    """Replays a fixed list of AIMessages, one per call."""

    script: list[AIMessage]
    calls: int = 0

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        msg = self.script[min(self.calls, len(self.script) - 1)]
        self.calls += 1
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> "ScriptedModel":
        return self

    @property
    def _llm_type(self) -> str:
        return "scripted"


def _tool_call(name: str, args: dict, call_id: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


def test_critic_calls_tools_and_records_audit(dirty_repo, monkeypatch):
    model = ScriptedModel(
        script=[
            _tool_call("list_changed_files", {}, "c1"),
            _tool_call("read_file", {"path": "config.py"}, "c2"),
            AIMessage(content="config.py line 1 holds an AWS key; security finding is correct."),
        ]
    )
    monkeypatch.setattr(critic_mod, "get_model", lambda role="critic": model)
    out = critic_mod.critic_node(
        {"repo_path": dirty_repo, "base_ref": "HEAD~1", "findings": [{"agent": "security"}]}
    )
    assert [c["tool"] for c in out["critic_tool_calls"]] == ["list_changed_files", "read_file"]
    assert "config.py" in out["critic_tool_calls"][0]["result"]
    assert "AKIA" in out["critic_tool_calls"][1]["result"]
    assert "AWS key" in out["critic_notes"]


def test_critic_loop_is_capped(clean_repo, monkeypatch):
    looping = ScriptedModel(script=[_tool_call("list_changed_files", {}, "c")])
    monkeypatch.setattr(critic_mod, "get_model", lambda role="critic": looping)
    out = critic_mod.critic_node({"repo_path": clean_repo, "findings": [{"agent": "tests"}]})
    assert len(out["critic_tool_calls"]) == critic_mod.MAX_CRITIC_STEPS
    assert "stopped after" in out["critic_notes"]  # model ignored the finalize request


def test_critic_finalizes_after_step_budget(clean_repo, monkeypatch):
    script = [_tool_call("list_changed_files", {}, f"c{i}") for i in range(critic_mod.MAX_CRITIC_STEPS)]
    script.append(AIMessage(content="Final review: sub() has no test."))
    model = ScriptedModel(script=script)
    monkeypatch.setattr(critic_mod, "get_model", lambda role="critic": model)
    out = critic_mod.critic_node({"repo_path": clean_repo, "findings": [{"agent": "tests"}]})
    assert len(out["critic_tool_calls"]) == critic_mod.MAX_CRITIC_STEPS
    assert out["critic_notes"] == "Final review: sub() has no test."


def test_critic_unknown_tool_is_blocked(clean_repo, monkeypatch):
    model = ScriptedModel(
        script=[_tool_call("run_shell", {"cmd": "rm -rf /"}, "x"), AIMessage(content="done")]
    )
    monkeypatch.setattr(critic_mod, "get_model", lambda role="critic": model)
    out = critic_mod.critic_node({"repo_path": clean_repo, "findings": [{"agent": "tests"}]})
    assert out["critic_tool_calls"][0]["result"].startswith("[guardrail] unknown tool")


def test_tools_reject_path_escape(clean_repo):
    tools = {t.name: t for t in make_critic_tools(clean_repo)}
    assert tools["read_file"].invoke({"path": "../../etc/passwd"}).startswith("[guardrail]")
    assert tools["read_file"].invoke({"path": ".git/config"}).startswith("[guardrail]")
    assert "def add" in tools["read_file"].invoke({"path": "app.py"})


def test_model_routing(monkeypatch):
    monkeypatch.delenv("SHIPCHECK_MODEL", raising=False)
    monkeypatch.delenv("SHIPCHECK_MODEL_CRITIC", raising=False)
    monkeypatch.delenv("SHIPCHECK_MODEL_SPECIALIST", raising=False)
    assert model_name_for("specialist") == "mistral-small-latest"
    assert model_name_for("critic") == "mistral-large-latest"
    monkeypatch.setenv("SHIPCHECK_MODEL_CRITIC", "mistral-medium-latest")
    assert model_name_for("critic") == "mistral-medium-latest"


def test_text_of_drops_thinking_blocks():
    from shipcheck.llm import text_of

    content = [
        {"type": "thinking", "thinking": [{"type": "text", "text": "hidden reasoning"}]},
        {"type": "text", "text": "Final answer."},
    ]
    assert text_of(content) == "Final answer."
    assert text_of("plain") == "plain"


def test_commit_log_tool(dirty_repo):
    tools = {t.name: t for t in make_critic_tools(dirty_repo)}
    out = tools["commit_log"].invoke({"n": 5})
    assert "regression + committed key" in out
