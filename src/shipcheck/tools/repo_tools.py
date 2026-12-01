"""Deterministic evidence collectors that run against a target git repo.

These are the ShipCheck "tools": git diff/log, a pytest run, a secret scanner
over the diff, a test-failure parser, and a breaking-change heuristic. They
return structured data so verdicts are rule-based and reproducible; the LLM
agents only add narrative on top.
"""
from __future__ import annotations

import os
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

# Credentials published in vendor documentation as examples. They match the
# patterns but are not live secrets (scanners such as gitleaks allow-list them).
KNOWN_EXAMPLE_SECRETS: frozenset[str] = frozenset({
    "AKIAIOSFODNN7EXAMPLE",
    "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
})

# Conventional Commits breaking-change markers:
#   footer/body:  "BREAKING CHANGE: ..." or "BREAKING-CHANGE: ..." (uppercase, per spec)
#   subject:      "feat!: ..." or "feat(api)!: ..." (the "!" form)
_BREAKING_FOOTER_RE = re.compile(r"^BREAKING[ -]CHANGE:", re.M)
_BREAKING_BANG_RE = re.compile(r"^(?:[0-9a-f]{4,40} )?[a-z]+(?:\([^)]*\))?!:", re.M)

_DEF_RE = re.compile(r"^\s*def\s+([A-Za-z_]\w*)\s*\(([^)]*)\)")
_PUBLIC_SURFACE_RE = re.compile(r"(^|/)(api|routes?|public|schema|migrations?|views?)(/|\.|$)", re.I)


def _run(cmd: list[str], cwd: str | Path, timeout: int = 180, env: dict[str, str] | None = None) -> str:
    try:
        # encoding="utf-8": on Windows the default (cp1252) cannot decode git/pytest
        # output containing non-ASCII characters, which crashed ingest.
        proc = subprocess.run(
            cmd, cwd=str(cwd), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout, env=env,
        )
        return ((proc.stdout or "") + (proc.stderr or "")).strip()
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


def git_log(repo_path: str | Path, base_ref: str | None = None, n: int = 50) -> str:
    """Commits in the range under review (base_ref..HEAD), with full messages.

    Bodies are included because Conventional Commits puts the
    `BREAKING CHANGE:` footer in the body, which `--oneline` would drop.
    """
    rng = [f"{base_ref}..HEAD"] if base_ref else []
    return _run(
        ["git", "log", *rng, f"-{n}", "--format=%h %s%n%b"], repo_path, timeout=30
    ) or "[no commits]"


def _test_env() -> dict[str, str]:
    """Environment for the target repo's test run.

    The server's own tracing settings must not leak into the target's tests:
    with LANGSMITH_TRACING=true inherited, a repo whose tests call LangChain
    would send traces over the network (190 s instead of ~5 s in practice).
    """
    env = dict(os.environ)
    env["LANGSMITH_TRACING"] = "false"
    env["LANGCHAIN_TRACING_V2"] = "false"
    env.pop("LANGSMITH_API_KEY", None)
    env.pop("LANGCHAIN_API_KEY", None)
    return env


def run_tests(repo_path: str | Path, timeout: int = 300) -> str:
    return _run(
        [sys.executable, "-m", "pytest", "-q", "--tb=line", "-p", "no:cacheprovider"],
        repo_path,
        timeout=timeout,
        env=_test_env(),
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
                        "known_example": any(k in line for k in KNOWN_EXAMPLE_SECRETS),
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


def _split_params(sig: str) -> list[str]:
    """Split a parameter list on top-level commas (ignores commas inside [] () {})."""
    parts, depth, cur = [], 0, ""
    for ch in sig:
        if ch in "[({":
            depth += 1
        elif ch in "])}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _param_name(param: str) -> str:
    return re.split(r"[:=]", param, maxsplit=1)[0].strip()


def _is_additive_change(old_sig: str, new_sig: str) -> bool:
    """True if the new signature only adds optional parameters.

    Every old parameter must still exist, in the same order, without losing a
    default; every new parameter must have a default or be *args/**kwargs/bare *.
    """
    old = _split_params(old_sig)
    new = _split_params(new_sig)
    old_names = [_param_name(p) for p in old]
    new_by_name = {_param_name(p): p for p in new}
    if [n for n in (_param_name(p) for p in new) if n in old_names] != old_names:
        return False
    for p in old:
        if "=" in p and "=" not in new_by_name[_param_name(p)]:
            return False  # a default was removed
    for p in new:
        name = _param_name(p)
        if name not in old_names and "=" not in p and not name.startswith("*"):
            return False  # new required parameter
    return True


def _is_private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def detect_breaking_changes(diff: str, commit_log: str) -> list[str]:
    """Heuristic breaking-change detection over a unified diff + commit log."""
    changes: list[str] = []
    if _BREAKING_FOOTER_RE.search(commit_log):
        changes.append("Commit log contains a BREAKING CHANGE footer")
    for m in _BREAKING_BANG_RE.finditer(commit_log):
        line = commit_log[m.start():].splitlines()[0]
        changes.append(f"Commit marked breaking with '!': {line[:100]}")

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
        if _is_private(name):
            continue  # private helpers are not part of the public API
        if name in added and _is_additive_change(sig, added[name]):
            continue  # only optional parameters added: backward-compatible
        if name not in added:
            changes.append(f"Removed function `{name}({sig})` — callers will break")
        elif added[name] != sig:
            changes.append(f"Signature changed for `{name}`: ({sig}) → ({added[name]})")
    for path in sorted(touched_public):
        changes.append(f"Change touches public surface: `{path}`")
    return changes


def collect_repo_evidence(repo_path: str, base_ref: str) -> dict[str, Any]:
    diff = git_diff(repo_path, base_ref)
    commit_log = git_log(repo_path, base_ref)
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
