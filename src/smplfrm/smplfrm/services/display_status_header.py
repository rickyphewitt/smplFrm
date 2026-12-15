"""The ``X-Smplfrm-Display`` header: which keys and values are allowed.

The frame sends this header on its image requests, for example
``lock=none;video=playing;video_time=advancing;fullscreen=1``. It is
untrusted input: only the keys and values in ``ALLOWED_VALUES`` are kept,
and a header longer than ``MAX_HEADER_LENGTH`` is ignored whole.

Both the status log (``middleware/display_status.py``) and the per-frame
status store (``services/frame_service.py``) read the header through
``parse_display_status``, so they always agree on what is allowed.
"""

import re
from typing import Optional

HEADER = "X-Smplfrm-Display"

# The full header is about 230 characters; 512 leaves room for long error
# names while keeping a hostile header from reaching the parser.
MAX_HEADER_LENGTH = 512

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
