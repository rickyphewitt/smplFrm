"""Log checks in scripts/upgrade_test.py.

The upgrade test fails on any OperationalError, Traceback or "no such table"
in the new image's logs, except in a record from a cause outside smplFrm
(Open-Meteo not answering the weather refresh). A traceback belongs to the
log record above it, so only that record is skipped.
"""

import runpy
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]
SCRIPT = runpy.run_path(str(REPO_ROOT / "scripts" / "upgrade_test.py"))
count_bad_words = SCRIPT["count_bad_words"]

WEATHER_TIMEOUT = """\
[2026-12-15 03:51:01,936: INFO/MainProcess] Found image with filename: a.jpg
[2026-12-15 03:51:12,143: ERROR/ForkPoolWorker-4] Task refresh_weather[46be8a6c] \
raised unexpected: OpenMeteoConnectionError('Timeout occurred')
Traceback (most recent call last):
asyncio.exceptions.CancelledError
Traceback (most recent call last):
open_meteo.exceptions.OpenMeteoConnectionError: Timeout occurred
"""

DB_ERROR = """\
2026-12-15 03:15:54,247 [ERROR] smplfrm.tasks: scan failed
Traceback (most recent call last):
django.db.utils.OperationalError: no such table: image_tag
"""


def test_weather_timeout_record_is_skipped():
    counts, allowed = count_bad_words([WEATHER_TIMEOUT])

    assert counts == {"OperationalError": 0, "Traceback": 0, "no such table": 0}
    assert len(allowed) == 1
    assert "refresh_weather" in allowed[0]


def test_database_error_is_counted_even_after_a_skipped_record():
    counts, allowed = count_bad_words([WEATHER_TIMEOUT + DB_ERROR])

    assert counts == {"OperationalError": 1, "Traceback": 1, "no such table": 1}
    assert len(allowed) == 1


def test_streams_are_split_separately():
    # A traceback at the top of stderr must not join the last stdout record.
    counts, _ = count_bad_words(
        [WEATHER_TIMEOUT, "Traceback (most recent call last):\n"]
    )

    assert counts["Traceback"] == 1


def test_raw_traceback_after_an_allowed_record_is_counted():
    # A crash with no timestamp of its own lands in the record above it.
    raw = (
        "Traceback (most recent call last):\n"
        "django.db.utils.OperationalError: no such table: image_tag\n"
    )
    counts, allowed = count_bad_words([WEATHER_TIMEOUT + raw])

    assert counts == {"OperationalError": 1, "Traceback": 1, "no such table": 1}
    assert len(allowed) == 1


def test_allow_list_matches_the_first_line_only():
    # The weather text further down does not make a database error allowed.
    record = (
        "2026-12-15 03:15:54,247 [ERROR] smplfrm.tasks: scan failed\n"
        "Traceback (most recent call last):\n"
        "  Task refresh_weather[1] raised unexpected: OpenMeteoConnectionError('x')\n"
        "open_meteo.exceptions.OpenMeteoConnectionError: x\n"
        "django.db.utils.OperationalError: no such table: image_tag\n"
    )
    counts, allowed = count_bad_words([record])

    assert allowed == []
    assert counts["OperationalError"] == 1
