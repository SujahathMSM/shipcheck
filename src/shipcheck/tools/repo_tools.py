"""Deterministic evidence collectors that run against a target git repo.

These are the ShipCheck "tools": git diff/log, a pytest run, a secret scanner
over the diff, a test-failure parser, and a breaking-change heuristic. They
return structured data so verdicts are rule-based and reproducible; the LLM
agents only add narrative on top.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Any

SECRET_PATTERNS: dict[str, str] = {
    "AWS access key ID": r"AKIA[0-9A-Z]{16}",
    "AWS secret access key": r"(?i)aws.{0,20}secret.{0,20}['\"][A-Za-z0-9/+=]{40}['\"]",
    "Private key block": r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----",
    "GitHub token": r"gh[pousr]_[A-Za-z0-9]{20,}",
    "Slack token": r"xox[baprs]-[A-Za-z0-9-]{10,}",
    "Generic credential assignment": (
        r"(?i)\b(api[_-]?key|secret|password|token|client[_-]?secret)\b"
        r"\s*[:=]\s*['\"][^'\"\s]{12,}['\"]"
    ),
}

_DEF_RE = re.compile(r"^\s*def\s+([A-Za-z_]\w*)\s*\(([^)]*)\)")
_PUBLIC_SURFACE_RE = re.compile(r"(^|/)(api|routes?|public|schema|migrations?|views?)(/|\.|$)", re.I)


def _run(cmd: list[str], cwd: str | Path, timeout: int = 180) -> str:
    try:
        proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
        return (proc.stdout + proc.stderr).strip()
    except FileNotFoundError:
        return f"[tool error] command not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return f"[tool error] timed out after {timeout}s: {' '.join(cmd)}"


def git_diff(repo_path: str | Path, base_ref: str) -> str:
    repo = Path(repo_path)
    out = _run(["git", "diff", f"{base_ref}...HEAD"], repo, timeout=60)
    if not out or out.startswith("[tool error]"):
        out = _run(["git", "diff", base_ref], repo, timeout=60)
    if not out or out.startswith("[tool error]"):
        out = _run(["git", "log", "-p", "-3"], repo, timeout=60)
    return out or "[no diff available]"


def git_log(repo_path: str | Path, n: int = 10) -> str:
    return _run(["git", "log", f"-{n}", "--oneline"], repo_path, timeout=30) or "[no commits]"


def run_tests(repo_path: str | Path, timeout: int = 300) -> str:
    return _run(
        [sys.executable, "-m", "pytest", "-q", "--tb=line", "-p", "no:cacheprovider"],
        repo_path,
        timeout=timeout,
    ) or "[pytest produced no output]"


def scan_diff(diff: str) -> list[dict[str, Any]]:
    """Scan added lines of a unified diff for secret patterns."""
    hits: list[dict[str, Any]] = []
    for lineno, line in enumerate(diff.splitlines(), start=1):
        if not line.startswith("+") or line.startswith("+++"):
            continue
        for name, pattern in SECRET_PATTERNS.items():
            if re.search(pattern, line):
                hits.append(
                    {
                        "pattern": name,
                        "line_no": lineno,
                        "excerpt": line.strip()[:160],
                    }
                )
    return hits


def parse_test_failures(test_output: str) -> list[str]:
    failures = [ln.strip() for ln in test_output.splitlines() if ln.startswith("FAILED")]
    if not failures:
        m = re.search(r"(\d+) failed", test_output)
        if m:
            failures = [f"{m.group(1)} test(s) failed — see full pytest output"]
    return failures


def detect_breaking_changes(diff: str, commit_log: str) -> list[str]:
    """Heuristic breaking-change detection over a unified diff + commit log."""
    changes: list[str] = []
    if re.search(r"BREAKING[ -]CHANGE:", commit_log):  # Conventional Commits footer/marker
        changes.append("Commit log contains a BREAKING CHANGE marker")

    removed: dict[str, str] = {}
    added: dict[str, str] = {}
    touched_public: set[str] = set()
    current_file = ""
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[6:]
            if _PUBLIC_SURFACE_RE.search(current_file):
                touched_public.add(current_file)
            continue
        m = _DEF_RE.match(line[1:] if line[:1] in "+-" else "")
        if line.startswith("-") and m:
            removed[m.group(1)] = m.group(2)
        elif line.startswith("+") and m:
            added[m.group(1)] = m.group(2)

    for name, sig in removed.items():
        if name not in added:
            changes.append(f"Removed function `{name}({sig})` — callers will break")
        elif added[name] != sig:
            changes.append(f"Signature changed for `{name}`: ({sig}) → ({added[name]})")
    for path in sorted(touched_public):
        changes.append(f"Change touches public surface: `{path}`")
    return changes


def collect_repo_evidence(repo_path: str, base_ref: str) -> dict[str, Any]:
    diff = git_diff(repo_path, base_ref)
    commit_log = git_log(repo_path)
    test_output = run_tests(repo_path)
    return {
        "diff": diff[-20000:],  # keep state bounded
        "commit_log": commit_log,
        "test_output": test_output[-8000:],
        "scan_hits": scan_diff(diff),
        "test_failures": parse_test_failures(test_output),
        "breaking_changes": detect_breaking_changes(diff, commit_log),
        "changed_files": len(
            {ln[6:] for ln in diff.splitlines() if ln.startswith("+++ b/")}
        ),
    }
