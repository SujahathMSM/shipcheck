from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

os.environ.setdefault("SHIPCHECK_FAKE_MODEL", "1")


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.email=t@example.com", "-c", "user.name=t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def _make_repo(root: Path, dirty: bool) -> str:
    repo = root / ("dirty" if dirty else "clean")
    repo.mkdir(parents=True)
    _git(repo, "init", "-b", "main")
    (repo / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (repo / "test_app.py").write_text(
        "from app import add\n\ndef test_add():\n    assert add(1, 2) == 3\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")
    if dirty:
        (repo / "config.py").write_text(
            'AWS_KEY = "AKIAIOSFODNN7EXAMPLE"\n', encoding="utf-8"
        )
        (repo / "test_app.py").write_text(
            "from app import add\n\ndef test_add():\n    assert add(1, 2) == 4\n",
            encoding="utf-8",
        )
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", "regression + committed key")
    else:
        (repo / "app.py").write_text(
            "def add(a, b):\n    return a + b\n\ndef sub(a, b):\n    return a - b\n",
            encoding="utf-8",
        )
        _git(repo, "add", ".")
        _git(repo, "commit", "-m", "additive change")
    return str(repo)


@pytest.fixture(scope="session")
def clean_repo(tmp_path_factory) -> str:
    return _make_repo(tmp_path_factory.mktemp("repos"), dirty=False)


@pytest.fixture(scope="session")
def dirty_repo(tmp_path_factory) -> str:
    return _make_repo(tmp_path_factory.mktemp("repos"), dirty=True)
