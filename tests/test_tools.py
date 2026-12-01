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
    changes = detect_breaking_changes("", "abc BREAKING CHANGE: drop v1 API")
    assert any("BREAKING CHANGE" in c for c in changes)


def test_breaking_marker_needs_conventional_form():
    # Prose that merely mentions the words is not a marker.
    assert detect_breaking_changes("", "abc refactor (BREAKING CHANGE marker absent)") == []
