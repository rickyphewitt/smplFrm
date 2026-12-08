"""Tests for docker/images/supervise.sh, the container's process supervisor.

Regression for #317: the entrypoint started Celery worker and beat with `&`
and nothing watched them, so beat could die while the container kept running.
`docker stop` also never reached Gunicorn or Celery, so it always hit the
timeout and ended with SIGKILL (exit 137).

Each test runs a small bash script that sources supervise.sh and starts fake
children. A fake child records the signal it received in a marker file.
"""

import shutil
import signal
import subprocess
import textwrap
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[5]
SUPERVISE = REPO_ROOT / "docker" / "images" / "supervise.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

# A child that runs until SIGTERM, then writes "term" to its marker file ($1).
FAKE_SERVICE = """\
#!/bin/bash
sleep 60 >/dev/null 2>&1 &
trap 'kill $!; echo term > "$1"; exit 0' TERM
wait
"""


def _script(tmp_path, body):
    (tmp_path / "service.sh").write_text(FAKE_SERVICE)
    script = tmp_path / "run.sh"
    script.write_text(
        textwrap.dedent(
            f"""\
            #!/bin/bash
            set -euo pipefail
            source {SUPERVISE}
            """
        )
        + textwrap.dedent(body)
    )
    return script


def _run(script, timeout=10):
    return subprocess.run(
        ["bash", str(script)], capture_output=True, text=True, timeout=timeout
    )


def _service(tmp_path, name):
    return f"bash {tmp_path / 'service.sh'} {tmp_path / name}"


def test_child_failure_stops_the_others_and_returns_its_status(tmp_path):
    script = _script(
        tmp_path,
        f"""\
        supervise_start svc-a {_service(tmp_path, "a")}
        supervise_start svc-b {_service(tmp_path, "b")}
        supervise_start crasher bash -c 'sleep 0.5; exit 3'
        supervise_wait
        """,
    )

    started = time.monotonic()
    result = _run(script)

    assert result.returncode == 3, result.stderr
    assert time.monotonic() - started < 5
    assert (tmp_path / "a").read_text().strip() == "term"
    assert (tmp_path / "b").read_text().strip() == "term"
    assert "crasher" in result.stdout


def test_child_exiting_zero_still_fails_the_container(tmp_path):
    script = _script(
        tmp_path,
        f"""\
        supervise_start svc-a {_service(tmp_path, "a")}
        supervise_start quitter bash -c 'sleep 0.5; exit 0'
        supervise_wait
        """,
    )

    result = _run(script)

    assert result.returncode == 1, result.stderr
    assert (tmp_path / "a").read_text().strip() == "term"


def test_child_that_died_before_wait_is_detected(tmp_path):
    # Order, not timing: the child is gone before supervise_wait starts.
    script = _script(
        tmp_path,
        f"""\
        supervise_start svc-a {_service(tmp_path, "a")}
        supervise_start early bash -c 'exit 4'
        sleep 1
        supervise_wait
        """,
    )

    result = _run(script)

    assert result.returncode == 4, result.stderr
    assert (tmp_path / "a").read_text().strip() == "term"


def test_sigterm_reaches_every_child_and_exits_zero(tmp_path):
    ready = tmp_path / "ready"
    script = _script(
        tmp_path,
        f"""\
        supervise_start svc-a {_service(tmp_path, "a")}
        supervise_start svc-b {_service(tmp_path, "b")}
        touch {ready}
        supervise_wait
        """,
    )
    proc = subprocess.Popen(
        ["bash", str(script)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 5
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        time.sleep(0.3)

        started = time.monotonic()
        proc.send_signal(signal.SIGTERM)
        stdout, stderr = proc.communicate(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()

    assert proc.returncode == 0, stderr
    assert time.monotonic() - started < 5
    # Each child's own status is logged: celery beat prints nothing on SIGTERM.
    assert "svc-a exited with status 0" in stdout
    assert "svc-b exited with status 0" in stdout
    assert (tmp_path / "a").read_text().strip() == "term"
    assert (tmp_path / "b").read_text().strip() == "term"
