"""Tests for scripts/generate_version.sh.

The image has no .git and no git, to keep it small, so the Dockerfile runs
the script at build time with SMPL_FRM_VERSION set from the publish workflow.
Locally the script still reads the tag or short hash from git.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[5]
SCRIPT = REPO_ROOT / "scripts" / "generate_version.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def _run(cwd, env_extra=None, path=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.pop("SMPL_FRM_VERSION", None)
    # Never pick up a repository above tmp_path.
    env["GIT_CEILING_DIRECTORIES"] = str(cwd.parent)
    if path is not None:
        env["PATH"] = path
    env.update(env_extra or {})
    out = cwd / "VERSION"
    subprocess.run(
        ["bash", str(SCRIPT), str(out)], cwd=cwd, env=env, check=True, timeout=10
    )
    return out.read_text().strip()


def _git(cwd, *args):
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def test_no_git_and_no_build_arg_writes_unknown(tmp_path):
    assert _run(tmp_path) == "unknown"


def test_no_git_uses_the_build_arg(tmp_path):
    assert _run(tmp_path, {"SMPL_FRM_VERSION": "v1.0.0"}) == "v1.0.0"


def test_git_binary_missing_uses_the_build_arg(tmp_path):
    # The runtime image has bash but no git on PATH.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "bash").symlink_to(shutil.which("bash"))
    assert (
        _run(tmp_path, {"SMPL_FRM_VERSION": "abc1234"}, path=str(bin_dir)) == "abc1234"
    )


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_git_repo_writes_short_hash_then_tag(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "init")
    short = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    assert _run(tmp_path, {"SMPL_FRM_VERSION": "ignored"}) == short

    _git(tmp_path, "tag", "v1.0.0")
    assert _run(tmp_path) == "v1.0.0"
