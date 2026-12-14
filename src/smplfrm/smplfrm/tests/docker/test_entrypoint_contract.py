"""Contract tests for docker/images/entrypoint.sh and gunicorn.conf.py.

Celery worker and beat used to start before `migrate`, so on an empty or
upgraded database beat crashed with `no such table` and the startup scan
failed. Migrations must finish before any supervised process starts.
"""

import json
import re
import runpy
from pathlib import Path

from smplfrm.services import health_service

REPO_ROOT = Path(__file__).resolve().parents[5]
ENTRYPOINT = REPO_ROOT / "docker" / "images" / "entrypoint.sh"
GUNICORN_CONF = REPO_ROOT / "src" / "smplfrm" / "gunicorn.conf.py"


def _lines():
    return [
        line.strip()
        for line in ENTRYPOINT.read_text().splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def _first_index(lines, needle):
    return next(i for i, line in enumerate(lines) if needle in line)


def test_migrations_run_before_any_process_starts():
    lines = _lines()

    collectstatic = _first_index(lines, "manage.py collectstatic")
    migrate = _first_index(lines, "manage.py migrate")
    first_start = _first_index(lines, "supervise_start")

    assert collectstatic < first_start
    assert migrate < first_start


def test_entrypoint_needs_no_make_uv_or_git():
    # The runtime image has none of them: uv stays in the builder
    # stage, make is not installed, and VERSION is written at build time.
    for line in _lines():
        words = line.split()
        assert "make" not in words, line
        assert "uv" not in words, line
        assert "git" not in words, line


def test_entrypoint_supervises_worker_beat_and_gunicorn():
    starts = [line for line in _lines() if line.startswith("supervise_start")]

    assert len(starts) == 3
    assert any("celery" in s and " worker" in s for s in starts)
    assert any("celery" in s and " beat" in s for s in starts)
    assert any("gunicorn smplfrm.wsgi:application" in s for s in starts)
    # make does not forward SIGTERM, so `docker stop` would never reach them.
    assert not any(" make " in s for s in starts)
    assert _lines()[-1] == "supervise_wait"


def test_gunicorn_config_keeps_the_previous_flags(monkeypatch):
    # The config sets the web start time; keep it out of other tests.
    monkeypatch.setenv("SMPL_FRM_WEB_STARTED_AT", "0")
    conf = runpy.run_path(str(GUNICORN_CONF))

    assert conf["bind"] == "0.0.0.0:8321"
    assert conf["graceful_timeout"] == 30
    assert conf["timeout"] == 30
    assert 2 <= conf["workers"] <= 8


def test_gunicorn_config_survives_unknown_cpu_count(monkeypatch):
    # os.cpu_count() returns None when the count cannot be determined.
    monkeypatch.setattr("os.cpu_count", lambda: None)
    monkeypatch.setenv("SMPL_FRM_WEB_STARTED_AT", "0")

    conf = runpy.run_path(str(GUNICORN_CONF))

    assert conf["workers"] == 3


ROLE_PATTERN = re.compile(r"^(\w+)\)$")


def _role_blocks():
    """Map each `case "$role"` branch label to its lines, up to `;;`."""
    blocks, current = {}, None
    for line in _lines():
        match = ROLE_PATTERN.match(line)
        if match:
            current = match.group(1)
            blocks[current] = []
        elif line == ";;":
            current = None
        elif current:
            blocks[current].append(line)
    return blocks


def test_entrypoint_has_web_worker_and_beat_roles():
    # One image, one service per role in the split compose.
    assert {"web", "worker", "beat"} <= set(_role_blocks())


def test_web_role_migrates_before_gunicorn():
    web = _role_blocks()["web"]
    migrate = _first_index(web, "manage.py migrate")
    gunicorn = _first_index(web, "gunicorn smplfrm.wsgi:application")
    assert migrate < gunicorn
    assert web[gunicorn].startswith("exec gosu smplfrm ")


def test_worker_and_beat_roles_exec_celery_as_smplfrm():
    blocks = _role_blocks()
    assert blocks["worker"][-1].startswith("exec gosu smplfrm python -m celery")
    assert blocks["worker"][-1].endswith("worker -E -l info")
    assert blocks["beat"][-1].startswith("exec gosu smplfrm python -m celery")
    assert blocks["beat"][-1].endswith("beat -l info")
    # Only the web service migrates; worker and beat wait for it first.
    for role in ("worker", "beat"):
        assert not any("manage.py migrate" in line for line in blocks[role]), role
        wait = _first_index(blocks[role], "manage.py wait_for_migrations")
        celery = _first_index(blocks[role], "-m celery")
        assert wait < celery, role
        # Under supervise_run so `docker stop` ends the wait at once.
        assert blocks[role][wait].startswith("supervise_run gosu smplfrm "), role


def test_unknown_role_exits_non_zero():
    text = ENTRYPOINT.read_text()
    assert re.search(r"^\s*\*\).*exit 2", text, re.M), "needs a catch-all branch"


def test_no_role_keeps_the_all_in_one_supervisor():
    # The supervised all-in-one start runs after the role branches, so only
    # a run with no role argument reaches it.
    lines = _lines()
    last_esac = max(i for i, line in enumerate(lines) if line == "esac")
    assert last_esac < _first_index(lines, "supervise_start")


DOCKERFILE = REPO_ROOT / "docker" / "images" / "Dockerfile"


def _healthcheck():
    """Return (options, command) from the Dockerfile HEALTHCHECK line."""
    text = DOCKERFILE.read_text().replace("\\\n", " ")
    match = re.search(r"^HEALTHCHECK (.*?) CMD (\[.*\])\s*$", text, re.M)
    assert match, "the image needs a HEALTHCHECK"
    options = dict(re.findall(r"--([a-z-]+)=(\S+)", match.group(1)))
    return options, json.loads(match.group(2))


def _seconds(value):
    assert value.endswith("s"), value
    return float(value[:-1])


def test_healthcheck_calls_ready_with_python_urllib():
    _options, command = _healthcheck()
    # The slim base has no curl or wget.
    assert command[:2] == ["python", "-c"]
    assert "urllib.request.urlopen" in command[2]
    assert "http://localhost:8321/ready" in command[2]
    assert not any(tool in " ".join(command) for tool in ("curl", "wget"))


def test_healthcheck_timeouts_fit_together():
    options, command = _healthcheck()
    urlopen_timeout = float(re.search(r"timeout=(\d+(?:\.\d+)?)", command[2]).group(1))
    # urllib gives up before Docker does, so a slow call ends as exit 1.
    assert urlopen_timeout < _seconds(options["timeout"])
    # Redis waits must fit inside one urllib call.
    assert health_service.REDIS_TIMEOUT < urlopen_timeout
    # Failures in the start period do not count; it covers the heartbeat grace.
    assert _seconds(options["start-period"]) >= health_service.STARTUP_GRACE
    assert int(options["retries"]) >= 1
