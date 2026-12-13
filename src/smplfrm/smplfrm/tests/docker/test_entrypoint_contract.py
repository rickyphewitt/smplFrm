"""Contract tests for docker/images/entrypoint.sh and gunicorn.conf.py.

Celery worker and beat used to start before `migrate`, so on an empty or
upgraded database beat crashed with `no such table` and the startup scan
failed. Migrations must finish before any supervised process starts.
"""

import runpy
from pathlib import Path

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
    # The runtime image has none of them (#322): uv stays in the builder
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


def test_gunicorn_config_keeps_the_previous_flags():
    conf = runpy.run_path(str(GUNICORN_CONF))

    assert conf["bind"] == "0.0.0.0:8321"
    assert conf["graceful_timeout"] == 30
    assert conf["timeout"] == 30
    assert 2 <= conf["workers"] <= 8


def test_gunicorn_config_survives_unknown_cpu_count(monkeypatch):
    # os.cpu_count() returns None when the count cannot be determined.
    monkeypatch.setattr("os.cpu_count", lambda: None)

    conf = runpy.run_path(str(GUNICORN_CONF))

    assert conf["workers"] == 3
