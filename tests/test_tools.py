from shipcheck.tools.repo_tools import (
    detect_breaking_changes,
    parse_test_failures,
    scan_diff,
)

DIFF_WITH_SECRET = """diff --git a/config.py b/config.py
+++ b/config.py
@@ -0,0 +1 @@
+AWS_KEY = "AKIAIOSFODNN7EXAMPLE"
"""

DIFF_BREAKING = """diff --git a/app.py b/app.py
+++ b/app.py
@@ -1,2 +1,2 @@
-def add(a, b):
+def add(a):
     return a
"""


def test_scan_diff_finds_aws_key():
    hits = scan_diff(DIFF_WITH_SECRET)
    assert any(h["pattern"] == "AWS access key ID" for h in hits)


def test_scan_diff_ignores_removals_and_context():
    clean = "--- a/x\n+++ b/x\n@@\n existing line\n-AKIAIOSFODNN7EXAMPLE\n"
    assert scan_diff(clean) == []


def test_parse_test_failures():
    out = "FAILED test_app.py::test_add - assert 3 == 4\n1 failed, 2 passed in 0.1s"
    failures = parse_test_failures(out)
    assert len(failures) == 1 and "test_add" in failures[0]
    assert parse_test_failures("3 passed in 0.1s") == []


def test_detect_breaking_changes_signature():
    changes = detect_breaking_changes(DIFF_BREAKING, "abc123 tweak")
    assert any("Signature changed for `add`" in c for c in changes)


def test_detect_breaking_changes_marker():
    # footer in the commit body, as `git log --format=%h %s%n%b` returns it
    log = "abc1234 refactor: new auth flow\nBREAKING CHANGE: /v1/login removed\n"
    changes = detect_breaking_changes("", log)
    assert any("BREAKING CHANGE footer" in c for c in changes)
    assert detect_breaking_changes("", "abc1234 x\nBREAKING-CHANGE: y\n")


def test_breaking_marker_needs_conventional_form():
    # Prose that merely mentions the words is not a marker.
    assert detect_breaking_changes("", "abc refactor (BREAKING CHANGE marker absent)") == []


def test_run_decodes_non_ascii_output(tmp_path):
    """git/pytest output with non-ASCII characters must not crash (Windows cp1252 bug)."""
    import subprocess

    from shipcheck.tools.repo_tools import git_diff

    def git(*a):
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a],
                       cwd=tmp_path, check=True, capture_output=True)

    git("init", "-b", "main")
    (tmp_path / "a.md").write_text("start\n", encoding="utf-8")
    git("add", "."); git("commit", "-m", "init")
    (tmp_path / "a.md").write_text("start\n→ · 🚦 \u008d\n", encoding="utf-8")
    git("add", "."); git("commit", "-m", "unicode")
    out = git_diff(str(tmp_path), "HEAD~1")
    assert "🚦" in out


def _sig_diff(old: str, new: str, name: str = "f") -> str:
    return f"diff --git a/m.py b/m.py\n+++ b/m.py\n@@\n-def {name}({old}):\n+def {name}({new}):\n"


def test_additive_optional_param_is_not_breaking():
    assert detect_breaking_changes(_sig_diff("prompt: str", 'prompt: str, role: str = "x"'), "") == []
    assert detect_breaking_changes(_sig_diff("", "role: str = 'a'"), "") == []
    # optional param inserted before **kwargs, with a type containing a comma
    assert detect_breaking_changes(
        _sig_diff("client, tid: str, **kw", "client, tid: str, seen: dict[str, int] | None = None, **kw"), ""
    ) == []


def test_required_param_or_removed_default_is_breaking():
    assert detect_breaking_changes(_sig_diff("a", "a, b"), "")
    assert detect_breaking_changes(_sig_diff("a, b=1", "a, b"), "")
    assert detect_breaking_changes(_sig_diff("a, b", "b, a"), "")


def test_private_functions_are_ignored():
    assert detect_breaking_changes(_sig_diff("a", "a, b", name="_helper"), "") == []
    assert detect_breaking_changes(_sig_diff("a", "b", name="__init__"), "")  # dunder is public


def test_known_example_key_is_marked():
    hits = scan_diff(DIFF_WITH_SECRET)
    assert hits and all(h["known_example"] for h in hits)
    real = scan_diff('+++ b/c.py\n+KEY = "AKIA1234567890ABCDEF"\n')
    assert real and not real[0]["known_example"]


def test_tests_run_without_tracing(monkeypatch):
    from shipcheck.tools.repo_tools import _test_env

    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "secret")
    env = _test_env()
    assert env["LANGSMITH_TRACING"] == "false" and "LANGSMITH_API_KEY" not in env


def test_bang_marker_in_subject():
    assert detect_breaking_changes("", "abc1234 feat!: drop v1 API\n")
    assert detect_breaking_changes("", "abc1234 fix(api)!: rename endpoint\n")
    assert detect_breaking_changes("", "feat(core)!: no hash prefix\n")
    # not markers: "!" elsewhere, lowercase footer, prose
    assert detect_breaking_changes("", "abc1234 feat: wow!: great\n") == []
    assert detect_breaking_changes("", "abc1234 docs: note\nbreaking change: lowercase\n") == []
    assert detect_breaking_changes("", "abc1234 chore: mention BREAKING CHANGE: inline\n") == []


def test_git_log_reads_range_and_bodies(tmp_path):
    import subprocess

    from shipcheck.tools.repo_tools import git_log

    def git(*a):
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a],
                       cwd=tmp_path, check=True, capture_output=True)

    git("init", "-b", "main")
    for i, msg in enumerate(["feat!: old breaking change", "feat: base", "refactor: x\n\nBREAKING CHANGE: y"]):
        (tmp_path / "f.txt").write_text(str(i), encoding="utf-8")
        git("add", "."); git("commit", "-m", msg)
    log = git_log(str(tmp_path), "HEAD~1")
    assert "BREAKING CHANGE: y" in log          # body is included
    assert "old breaking change" not in log     # commits outside the range are not
    assert any("footer" in c for c in detect_breaking_changes("", log))
