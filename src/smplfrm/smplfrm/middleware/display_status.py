"""Logs what each display reports about keeping its screen awake.

The frame sends an ``X-Smplfrm-Display`` header on its image requests, for
example ``lock=none;video=playing;video_time=advancing;fullscreen=1``. The
header is untrusted input: only the keys and values in ``ALLOWED_VALUES`` are
kept, and a header longer than ``MAX_HEADER_LENGTH`` is ignored whole.

One INFO line is logged per display (client IP plus User-Agent) when its
status changes, so the last line before a screen went dark names its state.
The latest status is also stored on the sending frame's own status row by
``FrameMiddleware``; this log keeps its IP plus User-Agent key so it still
works for a browser with no frame cookie.
iPad Safari sends a Mac User-Agent, so the header is what tells an iPad apart.
"""

import hashlib
import logging
import re
import time
from typing import Callable, Optional

from django.core.cache import cache
from django.http import HttpRequest, HttpResponse

logger = logging.getLogger(__name__)

HEADER = "X-Smplfrm-Display"

# The full header is about 230 characters; 512 leaves room for long error
# names while keeping a hostile header from reaching the parser.
MAX_HEADER_LENGTH = 512

# A User-Agent is logged as-is (escaped); real ones are under 300 characters.
MAX_USER_AGENT_LENGTH = 300

# A DOMException name such as NotAllowedError: letters only, so nothing
# else can ride into the log line.
_ERROR_NAME = r"[A-Za-z]{1,40}"

ALLOWED_VALUES = {
    "secure_context": re.compile(r"[01]"),
    "wake_lock_api": re.compile(r"[01]"),
    "lock": re.compile(rf"held|none|refused:{_ERROR_NAME}"),
    # MediaError codes are 1 to 4; 0 is an error event with no MediaError.
    "video": re.compile(rf"none|playing|paused|blocked:{_ERROR_NAME}|error:[0-4]"),
    "video_time": re.compile(r"advancing|stalled|none"),
    # Safari keeps the screen on only for an unmuted, non-looping video.
    "video_muted": re.compile(r"[01]|none"),
    "video_loop": re.compile(r"attr|manual|none"),
    "video_visible": re.compile(r"[01]|none"),
    # Times the frame undid Picture in Picture for its video.
    "video_pip": re.compile(r"none|\d{1,7}"),
    "fullscreen": re.compile(r"[01]"),
    # The matched CSS display-mode.
    "standalone": re.compile(r"browser|minimal-ui|standalone|fullscreen"),
    "visibility": re.compile(r"visible|hidden"),
    # Whole seconds since the last tap or key press; seven digits is over
    # 100 days.
    "gesture_age": re.compile(r"none|\d{1,7}"),
}

# Left out of the change check: it grows on every request.
_UNCOMPARED_KEYS = frozenset({"gesture_age"})

_CACHE_PREFIX = "display_status:"
# Long enough to span a night; a display unseen for a day logs again.
_CACHE_TIMEOUT_SECONDS = 24 * 60 * 60

# The header comes from unauthenticated requests, so lines are bounded.
# One display logs at most one line per this many seconds; a change inside
# that window is logged by the next request after it. The frame sends the
# header only on image requests, which are seconds to minutes apart.
LINE_INTERVAL_SECONDS = 2
# All displays together log at most this many lines a minute. Lines also
# create the per-display keys, so this caps new keys at 30 a minute, each
# kept for a day.
# shortcut: a fixed budget shared by every client, so a noisy host can use
# it up; key it per IP if that is ever reported.
MAX_LINES_PER_MINUTE = 30


def parse_display_status(raw: Optional[str]) -> Optional[str]:
    """Returns the allowed part of a status header, in a fixed key order.

    Unknown keys and values outside the allow-list are dropped, and the first
    value wins for a repeated key. Returns None when nothing is left or the
    header is longer than ``MAX_HEADER_LENGTH``.
    """
    if not raw or len(raw) > MAX_HEADER_LENGTH:
        return None
    found = {}
    for pair in raw.split(";"):
        key, sep, value = pair.partition("=")
        key, value = key.strip(), value.strip()
        pattern = ALLOWED_VALUES.get(key)
        if not sep or pattern is None or key in found:
            continue
        if pattern.fullmatch(value):
            found[key] = value
    if not found:
        return None
    return ";".join(f"{key}={found[key]}" for key in ALLOWED_VALUES if key in found)


def _compared_part(status: str) -> str:
    return ";".join(
        pair
        for pair in status.split(";")
        if pair.partition("=")[0] not in _UNCOMPARED_KEYS
    )


def display_key(ip: str, user_agent: str) -> str:
    """The cache key for one display's last logged status."""
    user_agent = (user_agent or "")[:MAX_USER_AGENT_LENGTH]
    digest = hashlib.sha256(f"{ip}|{user_agent}".encode()).hexdigest()
    return f"{_CACHE_PREFIX}{digest}"


def record_display_status(raw: Optional[str], ip: str, user_agent: str) -> None:
    """Logs one INFO line when this display's status has changed.

    The last status per IP and User-Agent is kept in the shared cache, so
    every Gunicorn worker sees the same one. Two workers can still both log
    one change if its requests arrive together; that only repeats a line.
    """
    status = parse_display_status(raw)
    if status is None:
        return
    user_agent = (user_agent or "")[:MAX_USER_AGENT_LENGTH]
    key = display_key(ip, user_agent)
    compared = _compared_part(status)
    try:
        if cache.get(key) == compared:
            return
        # Not stored when skipped, so the change is logged later.
        if not cache.add(f"{key}:recent", 1, timeout=LINE_INTERVAL_SECONDS):
            return
        budget_key = f"{_CACHE_PREFIX}budget:{int(time.time() // 60)}"
        cache.add(budget_key, 0, timeout=120)
        if cache.incr(budget_key) > MAX_LINES_PER_MINUTE:
            return
        cache.set(key, compared, timeout=_CACHE_TIMEOUT_SECONDS)
    except Exception:
        # Status logging must never break a photo request. Without the cache
        # every request would log, so skip this one instead.
        logger.debug("Display status cache unavailable", exc_info=True)
        return
    # %r escapes newlines and quotes in the untrusted User-Agent.
    logger.info("%s ip=%s ua=%r %s", HEADER, ip, user_agent, status)


class DisplayStatusMiddleware:
    """Passes a request's ``X-Smplfrm-Display`` header to the status log.

    The client IP is ``REMOTE_ADDR``: ``X-Forwarded-For`` is not trusted,
    so behind a reverse proxy every display shows the proxy's IP and is told
    apart by User-Agent alone.
    """

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        raw = request.headers.get(HEADER)
        if raw:
            record_display_status(
                raw,
                request.META.get("REMOTE_ADDR", ""),
                request.headers.get("User-Agent", ""),
            )
        return self.get_response(request)
