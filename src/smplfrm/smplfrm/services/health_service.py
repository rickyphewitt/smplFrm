"""Readiness checks for GET /ready and the heartbeats they read (#323).

The Celery worker and beat each write the current time to a Redis key:

- the worker on Celery's ``heartbeat_sent`` signal, which its event loop
  sends every 2 s (``celery.worker.heartbeat.Heart``), so a hung worker stops
  writing even when its process is still there;
- beat on every scheduler tick (``smplfrm.scheduler.HeartbeatScheduler``),
  at most 5 s apart with django-celery-beat (``DEFAULT_MAX_INTERVAL``).

Each writes at most once per ``HEARTBEAT_WRITE_INTERVAL`` to keep Redis
traffic low. /ready fails a heartbeat older than ``HEARTBEAT_MAX_AGE``.
"""

import logging
import os
import time
from typing import Callable, Optional

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry
from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

logger = logging.getLogger(__name__)

WORKER = "smplfrm:heartbeat:worker"
BEAT = "smplfrm:heartbeat:beat"

# One write per 10 s: 5 worker heartbeats or 2 beat ticks.
HEARTBEAT_WRITE_INTERVAL = 10

# 60 s = 6 write intervals. A busy event loop, a slow beat tick that syncs
# the schedule from SQLite, or a short Redis reconnect delays a write by a
# few seconds; six missed writes in a row means the process is stuck or gone.
# With the image HEALTHCHECK (30 s interval, 3 retries) a dead beat shows
# `unhealthy` about 60 + 90 = 150 s after it stopped.
HEARTBEAT_MAX_AGE = 60

# Seconds after the web server starts during which the worker and beat
# checks are skipped. In the split compose, worker and beat start only after
# the web service is healthy, so the web service must pass without them
# first. 60 s covers a Celery start (about 10 s here) on slow hardware.
STARTUP_GRACE = 60

# A /ready call must answer well inside the HEALTHCHECK timeout (5 s).
REDIS_TIMEOUT = 2

# Set by gunicorn.conf.py in the Gunicorn master. Without Gunicorn (the
# Django dev server, tests) this module's import time stands in.
STARTED_AT_ENV = "SMPL_FRM_WEB_STARTED_AT"
_IMPORTED_AT = time.time()
_client: Optional[redis.Redis] = None


def _redis_client() -> redis.Redis:
    """A Redis client with short timeouts, shared by this process.

    Separate from the Django cache client so a down Redis cannot make
    /ready wait longer than ``REDIS_TIMEOUT``. No retries: redis-py 8
    retries a failed call 10 times with backoff by default (about 4 s
    measured against a stopped Redis), which would push /ready past the
    HEALTHCHECK timeout. A missed heartbeat write is retried by the next one.
    """
    global _client
    if _client is None:
        _client = redis.Redis(
            host=settings.REDIS_HOST,
            port=6379,
            db=1,
            password=settings.REDIS_PASSWORD,
            socket_timeout=REDIS_TIMEOUT,
            socket_connect_timeout=REDIS_TIMEOUT,
            retry=Retry(NoBackoff(), 0),
        )
    return _client


def _web_started_at() -> float:
    try:
        return float(os.environ[STARTED_AT_ENV])
    except KeyError, ValueError:
        return _IMPORTED_AT


def migrations_applied() -> bool:
    """True when the database answers and no migration is unapplied.

    Used by `manage.py wait_for_migrations`. Any error, such as SQLite's
    lock while the web role migrates, counts as "not yet". The connection is
    closed after each try so the next one starts clean.
    """
    try:
        return HealthService._database() and HealthService._migrations()
    except Exception:
        return False
    finally:
        # Inside a transaction (tests) closing would break it.
        if not connection.in_atomic_block:
            connection.close()


class HealthService:
    """Runs the /ready checks. Each failure is named, never explained."""

    def __init__(
        self,
        client: Optional[redis.Redis] = None,
        started_at: Optional[float] = None,
        clock: Callable[[], float] = time.time,
    ):
        self._client = client
        self._started_at = _web_started_at() if started_at is None else started_at
        self._clock = clock

    def failed_checks(self) -> list[str]:
        """Return the names of the failed checks, in a fixed order."""
        failed = [
            name
            for name, check in (
                ("database", self._database),
                ("migrations", self._migrations),
                ("redis", self._redis),
            )
            if not self._passes(name, check)
        ]
        if self._clock() - self._started_at < STARTUP_GRACE:
            return failed
        if "redis" in failed:
            # The heartbeats live in Redis. Skip the reads so a hung Redis
            # costs one timeout, not three, and /ready stays under the
            # HEALTHCHECK timeout.
            return failed + ["worker", "beat"]
        for name, key in (("worker", WORKER), ("beat", BEAT)):
            if not self._passes(name, lambda key=key: self._fresh(key)):
                failed.append(name)
        return failed

    @staticmethod
    def _passes(name: str, check: Callable[[], bool]) -> bool:
        try:
            return bool(check())
        except Exception as exc:
            # Server log only; the response names the check and nothing else.
            logger.warning("Ready check %s failed: %s", name, type(exc).__name__)
            return False

    def _redis_or_default(self) -> redis.Redis:
        return self._client if self._client is not None else _redis_client()

    @staticmethod
    def _database() -> bool:
        connection.ensure_connection()
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            return cursor.fetchone() == (1,)

    @staticmethod
    def _migrations() -> bool:
        executor = MigrationExecutor(connection)
        return not executor.migration_plan(executor.loader.graph.leaf_nodes())

    def _redis(self) -> bool:
        return self._redis_or_default().ping()

    def _fresh(self, key: str) -> bool:
        value = self._redis_or_default().get(key)
        if value is None:
            return False
        return self._clock() - float(value) <= HEARTBEAT_MAX_AGE


class HeartbeatWriter:
    """Writes the current time to one heartbeat key, at most once per interval."""

    def __init__(
        self,
        key: str,
        client: Optional[redis.Redis] = None,
        clock: Callable[[], float] = time.time,
    ):
        self._key = key
        self._client = client
        self._clock = clock
        self._last_write: Optional[float] = None

    def beat(self) -> None:
        now = self._clock()
        if (
            self._last_write is not None
            and now - self._last_write < HEARTBEAT_WRITE_INTERVAL
        ):
            return
        try:
            client = self._client if self._client is not None else _redis_client()
            client.set(self._key, repr(now))
        except Exception as exc:
            # Never break the worker or beat over a heartbeat; /ready will
            # report the stale key. Retried on the next call.
            logger.warning("Heartbeat %s not written: %s", self._key, exc)
            return
        self._last_write = now
