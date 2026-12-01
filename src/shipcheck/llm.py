"""LLM factory for ShipCheck, with simple role-based model routing.

Routing: cheap, high-volume work (the three specialists writing short
narratives) goes to a small model; the critic, which plans and calls tools to
verify findings, goes to a larger model. Override per role with env vars:

    SHIPCHECK_MODEL_SPECIALIST   (default: mistral-small-latest)
    SHIPCHECK_MODEL_CRITIC       (default: mistral-large-latest)
    SHIPCHECK_MODEL              (legacy: applies to every role if set)

Tests / offline: a deterministic fake model when SHIPCHECK_FAKE_MODEL=1 or no
API key is present. Verdicts are decided by deterministic rules over tool
evidence, so the fake model is safe for e2e tests.
"""
from __future__ import annotations

import os
from typing import Any, Literal, Optional, Sequence

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult

Role = Literal["specialist", "critic"]

DEFAULT_MODELS: dict[str, str] = {
    "specialist": "mistral-small-latest",
    "critic": "mistral-large-latest",
}


class FakeShipModel(BaseChatModel):
    """Deterministic stand-in that acknowledges the evidence it was given.

    It never calls tools, so a tool-calling agent using it finishes in one step.
    """

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: Optional[list[str]] = None,
        run_manager: Optional[CallbackManagerForLLMRun] = None,
        **kwargs: object,
    ) -> ChatResult:
        prompt = messages[-1].content if messages else ""
        text = (
            f"[fake-model] Reviewed {len(str(prompt))} chars of evidence. "
            "No additional issues beyond what the raw evidence already shows."
        )
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> "FakeShipModel":
        return self

    @property
    def _llm_type(self) -> str:
        return "shipcheck-fake"


def model_name_for(role: Role) -> str:
    return (
        os.getenv(f"SHIPCHECK_MODEL_{role.upper()}")
        or os.getenv("SHIPCHECK_MODEL")
        or DEFAULT_MODELS[role]
    )


def get_model(role: Role = "specialist") -> BaseChatModel:
    if os.getenv("SHIPCHECK_FAKE_MODEL") == "1" or not os.getenv("MISTRAL_API_KEY"):
        return FakeShipModel()
    from langchain_mistralai import ChatMistralAI

    return ChatMistralAI(model=model_name_for(role), temperature=0)


def text_of(content: Any) -> str:
    """Return only the answer text from a model reply.

    Reasoning models (e.g. Mistral Magistral / large) return a list of content
    blocks such as {"type": "thinking", ...} and {"type": "text", "text": ...}.
    Keep the text blocks and drop the hidden reasoning.
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        return "\n".join(p for p in parts if p).strip()
    return str(content)


def review(prompt: str, role: Role = "specialist") -> str:
    """One-shot LLM review call with a graceful fallback."""
    try:
        return text_of(get_model(role).invoke([HumanMessage(content=prompt)]).content)
    except Exception as exc:  # never let prose generation break the pipeline
        return f"[llm unavailable: {exc}]"
