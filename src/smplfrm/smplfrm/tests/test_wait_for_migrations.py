"""Tests for `manage.py wait_for_migrations` (#323).

The worker and beat roles run it before Celery, so they start only once the
web role has migrated the shared database.
"""

from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase

from smplfrm.management.commands import wait_for_migrations as command
from smplfrm.services import health_service

MODULE = "smplfrm.management.commands.wait_for_migrations"


class FakeClock:
    """monotonic() and sleep() that advance together, so no test waits."""

    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def _run(results, **options):
    clock = FakeClock()
    out = StringIO()
    with (
        mock.patch(f"{MODULE}.migrations_applied", side_effect=results) as check,
        mock.patch(f"{MODULE}.time.monotonic", clock.monotonic),
        mock.patch(f"{MODULE}.time.sleep", clock.sleep),
    ):
        call_command("wait_for_migrations", stdout=out, **options)
    return clock, out.getvalue(), check


class TestWaitForMigrations(TestCase):
    def test_returns_at_once_when_migrations_are_applied(self):
        clock, out, check = _run([True])
        self.assertEqual(clock.sleeps, [])
        self.assertEqual(check.call_count, 1)
        self.assertIn("applied", out)

    def test_polls_every_interval_until_applied(self):
        clock, out, check = _run([False, False, False, True])
        self.assertEqual(clock.sleeps, [command.DEFAULT_INTERVAL] * 3)
        self.assertEqual(check.call_count, 4)
        self.assertIn("Waiting", out)

    def test_times_out_with_a_command_error(self):
        # CommandError exits 1, so the container's restart policy retries.
        with self.assertRaisesMessage(CommandError, "6"):
            _run([False] * 10, timeout=6, interval=2)

    def test_timeout_bounds_the_total_wait(self):
        clock = FakeClock()
        with (
            mock.patch(f"{MODULE}.migrations_applied", return_value=False),
            mock.patch(f"{MODULE}.time.monotonic", clock.monotonic),
            mock.patch(f"{MODULE}.time.sleep", clock.sleep),
            self.assertRaises(CommandError),
        ):
            call_command(
                "wait_for_migrations", timeout=5, interval=2, stdout=StringIO()
            )
        self.assertEqual(clock.now, 5)

    def test_logs_while_waiting_at_most_every_log_interval(self):
        polls = int(command.LOG_INTERVAL / command.DEFAULT_INTERVAL) * 3
        _clock, out, _check = _run([False] * polls + [True])
        lines = [line for line in out.splitlines() if line.startswith("Waiting")]
        self.assertGreaterEqual(len(lines), 2)
        self.assertLessEqual(len(lines), 4)

    def test_defaults_have_room_for_a_slow_migration(self):
        self.assertEqual(command.DEFAULT_INTERVAL, 2)
        self.assertGreaterEqual(command.DEFAULT_TIMEOUT, 120)


class TestMigrationsApplied(TestCase):
    def test_true_on_the_migrated_test_database(self):
        self.assertTrue(health_service.migrations_applied())

    def test_false_when_a_migration_is_unapplied(self):
        with mock.patch(
            "smplfrm.services.health_service.MigrationExecutor"
        ) as executor:
            executor.return_value.migration_plan.return_value = [("x", False)]
            self.assertFalse(health_service.migrations_applied())

    def test_false_and_no_raise_when_the_database_fails(self):
        # On a fresh install the web role may hold the SQLite write lock
        # while it migrates; the error must mean "not yet", not a crash.
        with mock.patch.object(
            connection, "ensure_connection", side_effect=Exception("locked")
        ):
            self.assertFalse(health_service.migrations_applied())
