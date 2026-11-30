"""Offline eval: run the graph over the fixture repos and check verdicts.

Usage: uv run python evals/eval_shipcheck.py
Exit code 0 = all expectations met. With a real MISTRAL_API_KEY and
SHIPCHECK_FAKE_MODEL unset, narratives come from the LLM but verdicts stay
rule-based, so expectations are identical.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("SHIPCHECK_FAKE_MODEL", "1")

from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from langgraph.types import Command  # noqa: E402

from shipcheck.graph import build_graph  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

CASES = [
    ("fixtures/repo-dirty", "no-ship", "no-ship"),
    ("fixtures/repo-clean", "ship", "ship"),
]


def main() -> int:
    subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "make_fixture_repos.py")],
        check=True,
        capture_output=True,
    )
    failures = 0
    print(f"{'case':<28} {'expected':<10} {'got':<10} result")
    print("-" * 62)
    for repo_rel, decision, expected in CASES:
        repo = str(ROOT / repo_rel)
        g = build_graph(checkpointer=InMemorySaver())
        cfg = {"configurable": {"thread_id": f"eval-{repo_rel}"}}
        state = g.invoke({"repo_path": repo, "base_ref": "HEAD~1"}, config=cfg)
        rec = state["__interrupt__"][0].value["recommendation"]
        state = g.invoke(Command(resume={"decision": decision}), config=cfg)
        got = state["verdict"]
        ok = got == expected and rec == expected
        failures += 0 if ok else 1
        print(f"{repo_rel:<28} {expected:<10} {got:<10} {'PASS' if ok else 'FAIL'} (rec={rec})")
    print("-" * 62)
    print("ALL PASS" if failures == 0 else f"{failures} FAILURE(S)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
