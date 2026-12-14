"""Code, tests and config must explain themselves in plain words.

A bare issue or pull request number, or a path to a local spec file, tells a
reader nothing unless they go and look it up, and local spec files are not in
the repository at all. Those references belong in commit messages, pull
request bodies and issue comments. This test fails when one shows up in the
project's own code and config.

What it catches, in tracked files under src/, tests/, docker/, scripts/,
.github/, plus the Makefile and pyproject.toml:

- a bare number reference such as "(#123)" or "see #45" (CSS files skipped,
  where "#333" is a colour);
- worded references such as "issue #12", "PR 289" or "pull request #7";
- GitHub issue and pull request links;
- paths into the local .kiro/specs folder.

What it misses: references written without a number pattern ("the health
check issue"), and numbers in CSS files. Markdown files are not scanned: the
docs keep release-note links to issues on purpose.
"""

import re
import shutil
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
SCANNED = ["src", "tests", "docker", "scripts", ".github", "Makefile", "pyproject.toml"]
TEXT_SUFFIXES = {
    ".py",
    ".js",
    ".mjs",
    ".css",
    ".html",
    ".sh",
    ".yml",
    ".yaml",
    ".toml",
    ".env",
    ".cfg",
    ".ini",
    ".txt",
}
TEXT_NAMES = {"Dockerfile", "Makefile"}
THIS_FILE = Path(__file__).resolve()

# A "#" followed by 2-5 digits, not part of a word, URL, HTML entity or a
# longer hex colour such as "#123456".
BARE_NUMBER = re.compile(r"(?<![\w&#/])#\d{2,5}\b")
WORDED = re.compile(r"\b(?:[Ii]ssues?|PRs?|[Pp]ull [Rr]equests?)\s+(?:#\d+|\d{2,})\b")
GITHUB_LINK = re.compile(r"github\.com/\S+/(?:issues|pull)/\d+")
SPEC_PATH = re.compile(r"\.kiro/specs")

# Files that still hold a reference on purpose. Each entry needs a reason.
ALLOWED = {
    # Rewritten by a separate open change that removes its reference; drop
    # this entry once that change is on main.
    "src/smplfrm/smplfrm/tests/docker/test_entrypoint_contract.py",
}


def _tracked_files():
    out = subprocess.run(
        ["git", "ls-files", "--", *SCANNED],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    for rel in out.splitlines():
        path = REPO_ROOT / rel
        if path.suffix in TEXT_SUFFIXES or path.name in TEXT_NAMES:
            yield rel, path


def find_references(text, is_css=False):
    """Return the issue, PR or spec references found in one file's text."""
    patterns = [WORDED, GITHUB_LINK, SPEC_PATH]
    if not is_css:
        patterns.append(BARE_NUMBER)
    hits = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for pattern in patterns:
            for match in pattern.finditer(line):
                hits.append((lineno, match.group(0)))
    return hits


class FindReferencesTest(unittest.TestCase):
    def test_flags_references(self):
        for text in [
            "# fixed in (#341)",
            '"""Regression test (issue #153)."""',
            "// see PR 289",
            "# https://github.com/o/r/pull/12",
            "# See .kiro/specs/some-spec.md",
        ]:
            self.assertTrue(find_references(text), text)

    def test_ignores_colours_and_plain_comments(self):
        for text, is_css in [
            ("border: 1px solid #333;", True),
            ('color = "#1a2b3c"', False),
            ('color = "#123456"', False),
            ("# a plain comment with 3 numbers 404", False),
            ("&#160;", False),
            ("url('/page#top')", False),
        ]:
            self.assertEqual(find_references(text, is_css), [], text)


@unittest.skipUnless(
    shutil.which("git") and (REPO_ROOT / ".git").exists(),
    "needs a git checkout to list tracked files",
)
class NoIssueRefsInCodeTest(unittest.TestCase):
    def test_no_issue_or_spec_references(self):
        found = []
        for rel, path in _tracked_files():
            if rel in ALLOWED or path.resolve() == THIS_FILE or not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for lineno, ref in find_references(text, is_css=path.suffix == ".css"):
                found.append(f"{rel}:{lineno}: {ref}")
        self.assertEqual(
            found,
            [],
            "Replace these with a plain-words reason (what and why); put the "
            "issue or PR number in the commit message or PR body instead.",
        )
