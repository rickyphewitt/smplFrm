"""The nightly library rescan: reading its cron setting and its beat entry."""

import importlib
import os
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.core.exceptions import ImproperlyConfigured
from django_celery_beat.models import CrontabSchedule

from smplfrm.settings import _parse_cron_schedule

VAR = "SMPL_FRM_LIBRARY_RESCAN_SCHEDULE"


def _reload_settings(**env):
    """Reload settings.py with *env* set, and the rescan variable unset unless given."""
    import smplfrm.settings as settings_module

    base = {k: v for k, v in os.environ.items() if k != VAR}
    with patch.dict(os.environ, {**base, **env}, clear=True):
        return importlib.reload(settings_module)


@pytest.fixture(autouse=True)
def _restore_settings():
    yield
    _reload_settings()


class TestParseCronSchedule:
    def test_reads_the_five_fields_in_the_given_timezone(self):
        schedule = _parse_cron_schedule(VAR, "30 2 * * 1-5", "Europe/Berlin")
        assert schedule.minute == {30}
        assert schedule.hour == {2}
        assert schedule.day_of_week == {1, 2, 3, 4, 5}
        assert schedule.tz == ZoneInfo("Europe/Berlin")

    @pytest.mark.django_db
    def test_beat_stores_the_timezone_with_the_schedule(self):
        schedule = _parse_cron_schedule(VAR, "0 3 * * *", "Europe/Berlin")
        row = CrontabSchedule.from_schedule(schedule)
        assert str(row.timezone) == "Europe/Berlin"
        assert (row.minute, row.hour) == ("0", "3")

    @pytest.mark.parametrize(
        "value,timezone",
        [("", "UTC"), ("   ", "UTC"), ("", "Mars/Olympus_Mons")],
    )
    def test_empty_turns_it_off_whatever_the_timezone(self, value, timezone):
        # A turned-off schedule does not read the timezone, so a bad
        # SMPL_FRM_TIMEZONE cannot stop startup.
        assert _parse_cron_schedule(VAR, value, timezone) is None

    @pytest.mark.parametrize(
        "value", ["0 3 * *", "0 3 * * * *", "nightly", "61 3 * * *", "0 25 * * *"]
    )
    def test_invalid_expression_names_the_variable(self, value):
        with pytest.raises(ImproperlyConfigured, match=VAR):
            _parse_cron_schedule(VAR, value, "UTC")

    @pytest.mark.parametrize(
        "now,due",
        [
            # Spring forward: clocks jump from 02:00 PST to 03:00 PDT.
            ("2027-03-14T01:59:00-08:00", False),
            ("2027-03-14T03:00:00-07:00", True),
            # Fall back: 03:00 PST, after the repeated 01:00 hour.
            ("2027-11-07T03:00:00-08:00", True),
        ],
    )
    def test_default_runs_at_three_local_across_daylight_saving(self, now, due):
        tz = ZoneInfo("America/Los_Angeles")
        schedule = _parse_cron_schedule(VAR, "0 3 * * *", "America/Los_Angeles")
        fixed_now = datetime.fromisoformat(now).astimezone(tz)
        schedule.nowfun = lambda: fixed_now
        last_run = (fixed_now - timedelta(days=1)).replace(hour=3, minute=0)
        if not due:
            assert not schedule.is_due(last_run).is_due
        else:
            assert schedule.is_due(last_run).is_due

    def test_unknown_timezone_names_both_variables(self):
        with pytest.raises(ImproperlyConfigured) as excinfo:
            _parse_cron_schedule(VAR, "0 3 * * *", "Mars/Olympus_Mons")
        assert "SMPL_FRM_TIMEZONE" in str(excinfo.value)
        assert VAR in str(excinfo.value)


class TestBeatEntry:
    def test_default_is_three_in_the_morning_in_smpl_frm_timezone(self):
        settings = _reload_settings(SMPL_FRM_TIMEZONE="Australia/Sydney")
        entry = settings.CELERY_BEAT_SCHEDULE["rescan-library"]
        assert entry["task"] == "scan_library"
        assert entry["schedule"].hour == {3}
        assert entry["schedule"].minute == {0}
        assert entry["schedule"].tz == ZoneInfo("Australia/Sydney")

    def test_custom_schedule_is_used(self):
        settings = _reload_settings(**{VAR: "*/15 * * * *"})
        schedule = settings.CELERY_BEAT_SCHEDULE["rescan-library"]["schedule"]
        assert schedule.minute == {0, 15, 30, 45}

    def test_empty_value_leaves_no_entry(self):
        settings = _reload_settings(**{VAR: ""})
        assert "rescan-library" not in settings.CELERY_BEAT_SCHEDULE
        assert "clear-old-tasks" in settings.CELERY_BEAT_SCHEDULE

    def test_invalid_value_fails_settings_load(self):
        with pytest.raises(ImproperlyConfigured, match=VAR):
            _reload_settings(**{VAR: "every night"})
