"""Read-only, repo-scoped tools the critic agent can call to verify findings.

Guardrails live here, not in the prompt:
- every path is resolved against the target repo and rejected if it escapes it
  (no `..`, no absolute paths, no symlinks pointing outside);
- tools are read-only (no writes, no shell beyond fixed git/grep invocations);
- output is truncated so one tool call cannot flood the model context.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from langchain_core.tools import BaseTool, StructuredTool

MAX_TOOL_OUTPUT = 4000


class ToolGuardrailError(ValueError):
    """Raised when a tool call would step outside the allowed sandbox."""


def _safe_path(repo: Path, rel_path: str) -> Path:
    root = repo.resolve()
    target = (root / rel_path).resolve()
    if target != root and root not in target.parents:
        raise ToolGuardrailError(f"path escapes repo: {rel_path!r}")
    if ".git" in target.relative_to(root).parts:
        raise ToolGuardrailError("access to .git internals is not allowed")
    return target


def _clip(text: str) -> str:
    if len(text) <= MAX_TOOL_OUTPUT:
        return text
    return text[:MAX_TOOL_OUTPUT] + f"\n...[truncated {len(text) - MAX_TOOL_OUTPUT} chars]"


def make_critic_tools(repo_path: str, base_ref: str = "HEAD~1") -> list[BaseTool]:
    """Build tools bound to one repo, so the model can never choose the repo."""
    repo = Path(repo_path)

    def read_file(path: str) -> str:
        """Read a text file from the repository under review. `path` is relative to the repo root."""
        try:
            target = _safe_path(repo, path)
        except ToolGuardrailError as exc:
            return f"[guardrail] {exc}"
        if not target.is_file():
            return f"[not found] {path}"
        return _clip(target.read_text(encoding="utf-8", errors="replace"))

    def list_changed_files() -> str:
        """List files changed between the base ref and HEAD."""
        out = subprocess.run(
            ["git", "diff", "--name-only", f"{base_ref}...HEAD"],
            cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        return _clip((out.stdout or out.stderr).strip() or "[no changed files]")

    def file_diff(path: str) -> str:
        """Show the diff of one changed file between the base ref and HEAD."""
        try:
            _safe_path(repo, path)
        except ToolGuardrailError as exc:
            return f"[guardrail] {exc}"
        out = subprocess.run(
            ["git", "diff", f"{base_ref}...HEAD", "--", path],
            cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        return _clip((out.stdout or out.stderr).strip() or f"[no diff for {path}]")

    def commit_log(n: int = 10) -> str:
        """Show the last n commit messages (subject and body), newest first. n is capped at 50."""
        n = max(1, min(int(n), 50))
        out = subprocess.run(
            ["git", "log", f"-{n}", "--format=%h %s%n%b"],
            cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        return _clip((out.stdout or out.stderr).strip() or "[no commits]")

    def search_repo(pattern: str) -> str:
        """Search tracked files for a regex pattern. Returns matching lines as path:line:text."""
        try:
            re.compile(pattern)
        except re.error as exc:
            return f"[invalid regex] {exc}"
        out = subprocess.run(
            ["git", "grep", "-n", "-E", "-e", pattern],
            cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        return _clip(out.stdout.strip() or "[no matches]")

    return [
        StructuredTool.from_function(read_file),
        StructuredTool.from_function(list_changed_files),
        StructuredTool.from_function(file_diff),
        StructuredTool.from_function(search_repo),
        StructuredTool.from_function(commit_log),
    ]
