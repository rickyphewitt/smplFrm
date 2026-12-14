"""Readiness checks for GET /ready and the heartbeats they read.

The Celery worker and beat each write the current time to a Redis key:

- the worker on Celery's ``heartbeat_sent`` signal, which its event loop
  sends every 2 s (``celery.worker.heartbeat.Heart``), so a hung worker stops
  writing even when its process is still there. The signal is sent only when
  worker events are on, which is why the worker always runs with ``-E``;
- beat on every scheduler tick (``smplfrm.scheduler.HeartbeatScheduler``),
  at most 5 s apart with django-celery-beat (``DEFAULT_MAX_INTERVAL``).

Each writes at most once per ``HEARTBEAT_WRITE_INTERVAL`` to keep Redis
traffic low. /ready fails a heartbeat older than ``HEARTBEAT_MAX_AGE``.

The keys live in the Celery broker database, not in the Django cache
database: the Clear Cache task flushes the cache database, which would wipe
the heartbeats and make /ready report worker and beat as down until their
next write.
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

CHECK_NAMES = ("database", "migrations", "redis", "worker", "beat")

# One write per 10 s: 5 worker heartbeats or 2 beat ticks.
HEARTBEAT_WRITE_INTERVAL = 10

# 60 s = 6 write intervals. A busy event loop, a slow beat tick that syncs
# the schedule from SQLite, or a short Redis reconnect delays a write by a
# few seconds; six missed writes in a row means the process is stuck or gone.
# With the image HEALTHCHECK (30 s interval, 3 retries) a dead beat shows
# `unhealthy` about 60 + 90 = 150 s after it stopped.
HEARTBEAT_MAX_AGE = 60

# Seconds after the web server starts during which the worker and beat
# checks are skipped. Worker and beat start together with the web service,
# wait for its migrations, then start Celery; 60 s covers that (about 35 s
# on a fresh install here) on slow hardware.
STARTUP_GRACE = 60

# Each Redis call waits at most this long. Worst case for one /ready call:
# up to 5 s for each of the two database checks when another process holds
# the SQLite write lock (Django's default SQLite `timeout`), plus up to 2 s
# for each of the three Redis calls: about 16 s. That is longer than the
# HEALTHCHECK timeout (5 s), so such a call counts as one failed check;
# Docker needs 3 in a row before it shows `unhealthy`.
REDIS_TIMEOUT = 2

# /ready answers from memory for this long, so a burst of calls costs one
# set of checks per Gunicorn worker. Docker calls every 30 s.
READY_CACHE_SECONDS = 2

# Set by gunicorn.conf.py in the Gunicorn master. Without Gunicorn (the
# Django dev server, tests) this module's import time stands in.
STARTED_AT_ENV = "SMPL_FRM_WEB_STARTED_AT"
_IMPORTED_AT = time.time()
_client: Optional[redis.Redis] = None
_ready_cache: dict = {}
_failing: set = set()


def _redis_client() -> redis.Redis:
    """A Redis client for the heartbeat keys, shared by this process.

    Built from CELERY_BROKER_URL, so host, port, password and database are
    set in one place (settings.py). Separate from the Django cache client so
    a down Redis cannot make /ready wait longer than ``REDIS_TIMEOUT``. No
    retries: redis-py 8 retries a failed call 10 times with backoff by
    default (about 4 s measured against a stopped Redis). A missed heartbeat
    write is retried by the next one.
    """
    global _client
    if _client is None:
        _client = redis.Redis.from_url(
            settings.CELERY_BROKER_URL,
            socket_timeout=REDIS_TIMEOUT,
            socket_connect_timeout=REDIS_TIMEOUT,
            retry=Retry(NoBackoff(), 0),
        )
    return _client


def _log_failure(name: str) -> None:
    """Log a failing check or write once per outage, with the traceback.

    Called from an ``except`` block. Later failures of the same name stay
    quiet until it works again, so a Redis outage does not write a line
    every few seconds. The log is server-side only; responses name the
    check and nothing else.
    """
    if name in _failing:
        return
    _failing.add(name)
    logger.error("Health check %s failed", name, exc_info=True)


def _log_success(name: str) -> None:
    if name in _failing:
        _failing.discard(name)
        logger.info("Health check %s works again", name)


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


def ready_failures() -> list[str]:
    """``HealthService().failed_checks()``, reused for READY_CACHE_SECONDS."""
    now = time.monotonic()
    cached = _ready_cache.get("result")
    if cached is not None and now - cached[0] < READY_CACHE_SECONDS:
        return list(cached[1])
    failed = HealthService().failed_checks()
    _ready_cache["result"] = (now, list(failed))
    return failed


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
        failed = []
        if not self._passes("database", self._database):
            # Applied migrations are read from the same database.
            failed += ["database", "migrations"]
        elif not self._passes("migrations", self._migrations):
            failed.append("migrations")
        if not self._passes("redis", self._redis):
            failed.append("redis")
        if self._clock() - self._started_at < STARTUP_GRACE:
            return failed
        if "redis" in failed:
            # The heartbeats live in Redis. Skip the reads so a hung Redis
            # costs one timeout, not three.
            return failed + ["worker", "beat"]
        for name, key in (("worker", WORKER), ("beat", BEAT)):
            if not self._passes(name, lambda key=key: self._fresh(key)):
                failed.append(name)
        return failed

    @staticmethod
    def _passes(name: str, check: Callable[[], bool]) -> bool:
        try:
            ok = bool(check())
        except Exception:
            _log_failure(name)
            return False
        if ok:
            _log_success(name)
        return ok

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
        self._last_try: Optional[float] = None

    def beat(self) -> None:
        now = self._clock()
        if (
            self._last_try is not None
            and now - self._last_try < HEARTBEAT_WRITE_INTERVAL
        ):
            return
        # Set before the write: a failed write also waits one interval, so a
        # Redis outage does not block the worker's event loop or beat's tick
        # on every heartbeat.
        self._last_try = now
        try:
            client = self._client if self._client is not None else _redis_client()
            client.set(self._key, repr(now))
        except Exception:
            # Never break the worker or beat over a heartbeat; /ready will
            # report the stale key.
            _log_failure(f"heartbeat {self._key}")
            return
        _log_success(f"heartbeat {self._key}")
