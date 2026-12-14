"""Tests for HealthService: the /ready checks and the heartbeats."""

import os
import runpy
import time
from pathlib import Path
from unittest import mock

import redis
from django.conf import settings
from django.db import connection
from django.test import TestCase

from smplfrm.services.health_service import (
    BEAT,
    HEARTBEAT_MAX_AGE,
    HEARTBEAT_WRITE_INTERVAL,
    STARTED_AT_ENV,
    STARTUP_GRACE,
    WORKER,
    HealthService,
    HeartbeatWriter,
)

NOW = 1_800_000_000.0


class FakeRedis:
    """In-memory stand-in for the few redis.Redis calls the service makes."""

    def __init__(self):
        self.data = {}
        self.down = False

    def _check(self):
        if self.down:
            # Real errors can carry the host and password-bearing URL.
            raise redis.ConnectionError("redis://:s3cret@cache:6379 refused")

    def ping(self):
        self._check()
        return True

    def get(self, key):
        self._check()
        return self.data.get(key)

    def set(self, key, value):
        self._check()
        self.data[key] = str(value).encode()


def _service(fake, started_at=NOW - STARTUP_GRACE - 1, now=NOW):
    return HealthService(client=fake, started_at=started_at, clock=lambda: now)


def _fresh(fake, now=NOW):
    fake.data[WORKER] = str(now - 1).encode()
    fake.data[BEAT] = str(now - 1).encode()


class TestReadyChecks(TestCase):
    def test_all_checks_pass(self):
        fake = FakeRedis()
        _fresh(fake)
        self.assertEqual(_service(fake).failed_checks(), [])

    def test_database_down_fails_database_and_migrations(self):
        # Applied migrations are read from the database, so they fail too.
        fake = FakeRedis()
        _fresh(fake)
        with mock.patch.object(
            connection, "ensure_connection", side_effect=Exception("/app/db")
        ):
            self.assertEqual(_service(fake).failed_checks(), ["database", "migrations"])

    def test_unapplied_migration_fails_migrations(self):
        fake = FakeRedis()
        _fresh(fake)
        with mock.patch(
            "smplfrm.services.health_service.MigrationExecutor"
        ) as executor:
            executor.return_value.migration_plan.return_value = [("x", False)]
            self.assertEqual(_service(fake).failed_checks(), ["migrations"])

    def test_redis_down_fails_redis_worker_and_beat(self):
        # The heartbeats live in Redis, so they cannot be confirmed either.
        fake = FakeRedis()
        _fresh(fake)
        fake.down = True
        self.assertEqual(_service(fake).failed_checks(), ["redis", "worker", "beat"])

    def test_redis_down_skips_the_heartbeat_reads(self):
        # One Redis timeout per /ready call keeps it under the 5 s
        # HEALTHCHECK timeout.
        client = mock.Mock()
        client.ping.side_effect = redis.TimeoutError()
        service = HealthService(client=client, started_at=0, clock=lambda: NOW)
        self.assertEqual(service.failed_checks(), ["redis", "worker", "beat"])
        client.get.assert_not_called()

    def test_stale_worker_heartbeat_fails_worker(self):
        fake = FakeRedis()
        _fresh(fake)
        fake.data[WORKER] = str(NOW - HEARTBEAT_MAX_AGE - 1).encode()
        self.assertEqual(_service(fake).failed_checks(), ["worker"])

    def test_stale_beat_tick_fails_beat(self):
        fake = FakeRedis()
        _fresh(fake)
        fake.data[BEAT] = str(NOW - HEARTBEAT_MAX_AGE - 1).encode()
        self.assertEqual(_service(fake).failed_checks(), ["beat"])

    def test_missing_heartbeats_fail_after_the_grace(self):
        fake = FakeRedis()
        self.assertEqual(_service(fake).failed_checks(), ["worker", "beat"])

    def test_heartbeat_at_exactly_max_age_passes(self):
        fake = FakeRedis()
        _fresh(fake)
        fake.data[BEAT] = str(NOW - HEARTBEAT_MAX_AGE).encode()
        self.assertEqual(_service(fake).failed_checks(), [])

    def test_garbage_heartbeat_value_fails(self):
        fake = FakeRedis()
        _fresh(fake)
        fake.data[WORKER] = b"not-a-number"
        self.assertEqual(_service(fake).failed_checks(), ["worker"])

    def test_heartbeats_are_not_checked_during_the_startup_grace(self):
        # In the split compose, worker and beat start only once the web
        # service is healthy, so the web service must pass without them first.
        fake = FakeRedis()
        fake.data[BEAT] = str(NOW - 10 * HEARTBEAT_MAX_AGE).encode()
        service = _service(fake, started_at=NOW - STARTUP_GRACE + 1)
        self.assertEqual(service.failed_checks(), [])

    def test_redis_is_still_checked_during_the_grace(self):
        fake = FakeRedis()
        fake.down = True
        service = _service(fake, started_at=NOW)
        self.assertEqual(service.failed_checks(), ["redis"])


class TestHeartbeatWriter(TestCase):
    def test_first_beat_writes_the_current_time(self):
        fake = FakeRedis()
        HeartbeatWriter(BEAT, client=fake, clock=lambda: NOW).beat()
        self.assertEqual(float(fake.data[BEAT]), NOW)

    def test_writes_at_most_once_per_interval(self):
        fake = FakeRedis()
        now = [NOW]
        writer = HeartbeatWriter(WORKER, client=fake, clock=lambda: now[0])
        writer.beat()
        now[0] = NOW + HEARTBEAT_WRITE_INTERVAL - 1
        writer.beat()
        self.assertEqual(float(fake.data[WORKER]), NOW)
        now[0] = NOW + HEARTBEAT_WRITE_INTERVAL
        writer.beat()
        self.assertEqual(float(fake.data[WORKER]), NOW + HEARTBEAT_WRITE_INTERVAL)

    def test_redis_error_does_not_raise_and_retries_after_one_interval(self):
        # A failed write also waits one interval, so an outage does not
        # block the worker or beat on every heartbeat.
        fake = FakeRedis()
        fake.down = True
        now = [NOW]
        writer = HeartbeatWriter(WORKER, client=fake, clock=lambda: now[0])
        writer.beat()
        fake.down = False
        writer.beat()
        self.assertNotIn(WORKER, fake.data)
        now[0] = NOW + HEARTBEAT_WRITE_INTERVAL
        writer.beat()
        self.assertEqual(float(fake.data[WORKER]), now[0])

    def test_heartbeat_written_by_writer_passes_ready(self):
        fake = FakeRedis()
        HeartbeatWriter(WORKER, client=fake, clock=lambda: NOW).beat()
        HeartbeatWriter(BEAT, client=fake, clock=lambda: NOW).beat()
        self.assertEqual(_service(fake).failed_checks(), [])


class TestHeartbeatCadence(TestCase):
    """Writer and reader together, on a simulated clock."""

    def _ready_at(self, fake, now):
        service = HealthService(client=fake, started_at=0, clock=lambda: now)
        return service.failed_checks()

    def test_steady_heartbeats_keep_ready_passing(self):
        # The worker sends a heartbeat every 2 s and beat ticks at most every
        # 5 s; /ready must never fail between writes.
        fake = FakeRedis()
        now = [NOW]
        worker = HeartbeatWriter(WORKER, client=fake, clock=lambda: now[0])
        beat = HeartbeatWriter(BEAT, client=fake, clock=lambda: now[0])
        for step in range(0, 300, 1):
            now[0] = NOW + step
            if step % 2 == 0:
                worker.beat()
            if step % 5 == 0:
                beat.beat()
            self.assertEqual(self._ready_at(fake, now[0]), [], step)

    def test_stopped_beat_fails_right_after_max_age(self):
        fake = FakeRedis()
        HeartbeatWriter(WORKER, client=fake, clock=lambda: NOW).beat()
        HeartbeatWriter(BEAT, client=fake, clock=lambda: NOW).beat()
        fake.data[WORKER] = str(NOW + 10**6).encode()  # keep the worker fresh
        first_fail = next(
            step
            for step in range(0, 1000)
            if "beat" in self._ready_at(fake, NOW + step)
        )
        self.assertEqual(first_fail, HEARTBEAT_MAX_AGE + 1)


class TestWebStartTime(TestCase):
    """The startup grace counts from the Gunicorn master's start."""

    def test_grace_uses_the_gunicorn_start_time(self):
        fake = FakeRedis()
        with mock.patch.dict(os.environ, {STARTED_AT_ENV: str(NOW - 1)}):
            service = HealthService(client=fake, clock=lambda: NOW)
            self.assertEqual(service.failed_checks(), [])
        with mock.patch.dict(
            os.environ, {STARTED_AT_ENV: str(NOW - STARTUP_GRACE - 1)}
        ):
            service = HealthService(client=fake, clock=lambda: NOW)
            self.assertEqual(service.failed_checks(), ["worker", "beat"])

    def test_gunicorn_config_sets_the_start_time_once(self):
        conf = Path(settings.BASE_DIR) / "gunicorn.conf.py"
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(STARTED_AT_ENV, None)
            runpy.run_path(str(conf))
            first = os.environ[STARTED_AT_ENV]
            runpy.run_path(str(conf))
            self.assertEqual(os.environ[STARTED_AT_ENV], first)
            self.assertAlmostEqual(float(first), time.time(), delta=60)


class TestRedisClient(TestCase):
    def test_client_has_short_timeouts_and_no_retries(self):
        from smplfrm.services import health_service

        with mock.patch.object(health_service, "_client", None):
            client = health_service._redis_client()
        kwargs = client.connection_pool.connection_kwargs
        self.assertEqual(kwargs["socket_timeout"], health_service.REDIS_TIMEOUT)
        self.assertEqual(kwargs["socket_connect_timeout"], health_service.REDIS_TIMEOUT)
        self.assertEqual(client.get_retry().get_retries(), 0)

    def test_client_uses_the_broker_database_from_settings(self):
        from smplfrm.services import health_service

        with mock.patch.object(health_service, "_client", None):
            kwargs = health_service._redis_client().connection_pool.connection_kwargs
        self.assertEqual(kwargs["host"], settings.REDIS_HOST)
        self.assertEqual(kwargs["password"], settings.REDIS_PASSWORD)
        self.assertEqual(kwargs.get("db", 0), 0)


class TestClearCacheKeepsHeartbeats(TestCase):
    """The Clear Cache task flushes the cache database, not the broker's."""

    KEY = "smplfrm:heartbeat:test-clear-cache"

    def test_cache_clear_does_not_remove_a_heartbeat(self):
        from django.core.cache import cache

        from smplfrm.services import health_service

        with mock.patch.object(health_service, "_client", None):
            client = health_service._redis_client()
            try:
                HeartbeatWriter(self.KEY, client=client).beat()
                self.assertIsNotNone(client.get(self.KEY))
                cache.clear()
                self.assertIsNotNone(client.get(self.KEY))
            finally:
                client.delete(self.KEY)
