"""Create two demo target repos under fixtures/: one clean, one dirty.

The dirty repo contains the canonical AWS *documentation example* key
(AKIAIOSFODNN7EXAMPLE — not a real credential) and a failing test, so a
ShipCheck run deterministically recommends no-ship.

Usage: uv run python scripts/make_fixture_repos.py
"""
from __future__ import annotations

import subprocess
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.email=shipcheck@example.com", "-c", "user.name=ShipCheck", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def _make_repo(name: str, dirty: bool) -> Path:
    repo = FIXTURES / name
    if repo.exists():
        return repo
    repo.mkdir(parents=True)
    _git(repo, "init", "-b", "main")
    (repo / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (repo / "test_app.py").write_text(
        "from app import add\n\ndef test_add():\n    assert add(1, 2) == 3\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial: add() with passing test")
    if dirty:
        (repo / "config.py").write_text(
            'AWS_KEY = "AKIAIOSFODNN7EXAMPLE"  # oops, committed credential\n',
            encoding="utf-8",
        )
        (repo / "test_app.py").write_text(
            "from app import add\n\ndef test_add():\n    assert add(1, 2) == 4  # regression\n",
            encoding="utf-8",
        )
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", "refactor + config (BREAKING CHANGE marker absent)")
    else:
        (repo / "app.py").write_text(
            "def add(a, b):\n    return a + b\n\ndef sub(a, b):\n    return a - b\n",
            encoding="utf-8",
        )
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", "add sub() — additive, tests still green")
    return repo


def main() -> None:
    clean = _make_repo("repo-clean", dirty=False)
    dirty = _make_repo("repo-dirty", dirty=True)
    print(f"clean fixture: {clean}")
    print(f"dirty fixture: {dirty}")


if __name__ == "__main__":
    main()
