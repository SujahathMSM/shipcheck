"""LLM factory for ShipCheck.

Production: ChatMistralAI (MISTRAL_API_KEY from env, model via SHIPCHECK_MODEL).
Tests / offline: a deterministic fake model when SHIPCHECK_FAKE_MODEL=1 or no
API key is present. Verdicts are decided by deterministic rules over tool
evidence, so the fake model is safe for e2e tests — the LLM only writes
narrative prose.
"""
from __future__ import annotations

import os
from typing import Optional

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult


class FakeShipModel(BaseChatModel):
    """Deterministic stand-in that acknowledges the evidence it was given."""

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: Optional[list[str]] = None,
        run_manager: Optional[CallbackManagerForLLMRun] = None,
        **kwargs: object,
    ) -> ChatResult:
        prompt = messages[-1].content if messages else ""
        text = (
            f"[fake-model] Reviewed {len(prompt)} chars of evidence. "
            "No additional issues beyond what the raw evidence already shows."
        )
        return ChatResult(generations=[ChatGeneration(message=HumanMessage(content=text))])

    @property
    def _llm_type(self) -> str:
        return "shipcheck-fake"


def get_model() -> BaseChatModel:
    if os.getenv("SHIPCHECK_FAKE_MODEL") == "1" or not os.getenv("MISTRAL_API_KEY"):
        return FakeShipModel()
    from langchain_mistralai import ChatMistralAI

    return ChatMistralAI(
        model=os.getenv("SHIPCHECK_MODEL", "mistral-small-latest"),
        temperature=0,
    )


def review(prompt: str) -> str:
    """One-shot LLM review call with a graceful fallback."""
    try:
        return str(get_model().invoke([HumanMessage(content=prompt)]).content)
    except Exception as exc:  # never let prose generation break the pipeline
        return f"[llm unavailable: {exc}]"
