"""Locks a user name after too many wrong passwords.

Five wrong passwords for one name within fifteen minutes lock that name for
fifteen minutes, counted from the fifth. While a name is locked even the right
password is refused, so a guesser learns nothing from a lock. A right password
clears the count of wrong ones, but never lifts a lock that has begun.

Logging in and changing a password share these counts: a wrong current
password counts like a wrong login password.

The counts live in the shared cache, so every web worker sees them. If the
cache cannot be read or written, the request is refused with a 503 and never
let through: a lock that failed open would let a guesser switch it off by
breaking the cache.

The name is lower-cased and cut to a fixed length, then hashed, so a name that
does not exist is counted like one that does and nothing stored shows a name.
"""

import hashlib
import logging
import math
import time

from django.core.cache import cache

from smplfrm.jsonapi.exceptions import ServiceUnavailableError
from smplfrm.services.user_service import UserService

logger = logging.getLogger(__name__)

MAX_FAILURES = 5
# Seconds. The count starts at the first wrong password and ends this long
# after it.
FAILURE_WINDOW = 15 * 60
LOCK_LENGTH = 15 * 60
# A user name is at most 150 characters; anything longer cannot name a user,
# and cutting it keeps the key short.
NAME_LIMIT = 151


def _now() -> float:
    return time.time()


def _keys(username: str) -> tuple[str, str]:
    digest = hashlib.sha256(username.lower()[:NAME_LIMIT].encode()).hexdigest()
    return f"login_failures:{digest}", f"login_lock:{digest}"


def _who(username: str) -> str:
    """The public id of the user for a log line, or ``unknown``.

    A name that belongs to no account, or to more than one, has no single user
    to name. The name itself is never logged.
    """
    try:
        found = list(UserService.find_by_username(username)[:2])
    except Exception:
        return "unknown"
    return found[0].external_id if len(found) == 1 else "unknown"


def seconds_left(username: str) -> int:
    """Seconds until the name may log in again; 0 when it is not locked.

    Raises:
        ServiceUnavailableError: the cache cannot be read
    """
    _, lock_key = _keys(username)
    try:
        ends = cache.get(lock_key)
    except Exception as e:
        logger.error("Login lock unreadable", exc_info=True)
        raise ServiceUnavailableError() from e
    if ends is None:
        return 0
    return max(math.ceil(ends - _now()), 0)


def record_failure(username: str) -> None:
    """Counts a wrong password. The fifth one starts the lock.

    Raises:
        ServiceUnavailableError: the cache cannot be written
    """
    failures_key, lock_key = _keys(username)
    try:
        cache.add(failures_key, 0, timeout=FAILURE_WINDOW)
        try:
            count = cache.incr(failures_key)
        except ValueError:
            # The count ran out between the two calls: this is the first.
            cache.set(failures_key, 1, timeout=FAILURE_WINDOW)
            count = 1
        started = count >= MAX_FAILURES
        if started:
            cache.set(lock_key, _now() + LOCK_LENGTH, timeout=LOCK_LENGTH)
            cache.delete(failures_key)
    except Exception as e:
        logger.error("Login lock not written", exc_info=True)
        raise ServiceUnavailableError() from e
    if started:
        logger.info(
            "Login lock started: user=%s wrong_passwords=%d locked_for_minutes=%d",
            _who(username),
            MAX_FAILURES,
            LOCK_LENGTH // 60,
        )


def clear_failures(username: str) -> None:
    """Forgets the wrong passwords counted for the name. A lock stays.

    Raises:
        ServiceUnavailableError: the cache cannot be written
    """
    failures_key, _ = _keys(username)
    try:
        cache.delete(failures_key)
    except Exception as e:
        logger.error("Login lock not written", exc_info=True)
        raise ServiceUnavailableError() from e


def clear_lock(username: str) -> None:
    """Forgets the count and the lock of a name. Used by the host command that
    resets a password.

    Raises:
        Exception: whatever the cache raises; the caller decides what a cache
            that is down means
    """
    failures_key, lock_key = _keys(username)
    cache.delete_many([failures_key, lock_key])
