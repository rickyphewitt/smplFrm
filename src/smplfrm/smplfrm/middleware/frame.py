"""Finds which frame sent a request, from its credential cookie.

Sets ``request.frame`` to the live frame named by the cookie, or None. It
never creates a frame: only the frame page registers one, so an API call
without a cookie leaves no record behind.

For a known frame it also records last-seen and the ``X-Smplfrm-Display``
status on that frame's own status row. The status therefore belongs to the
frame, not to an IP address and User-Agent pair, so two frames behind one
router with the same browser keep separate status.

Only the frame page and ``/api/`` are looked at. ``/health`` and ``/ready``
are left alone: Docker calls them every 30 s with no cookie, and ``/health``
must not touch the database.
"""

import logging
from typing import Callable

from django.http import HttpRequest, HttpResponse

from smplfrm.services.display_status_header import HEADER
from smplfrm.services.frame_service import COOKIE_NAME, FrameService

logger = logging.getLogger(__name__)


def _is_frame_path(path: str) -> bool:
    return path == "/" or path.startswith("/api/")


class FrameMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]):
        self.get_response = get_response
        self.service = FrameService()

    def __call__(self, request: HttpRequest) -> HttpResponse:
        request.frame = None
        if _is_frame_path(request.path_info):
            frame = self.service.from_credential(request.COOKIES.get(COOKIE_NAME))
            request.frame = frame
            if frame is not None:
                try:
                    self.service.record_request(
                        frame,
                        request.META.get("REMOTE_ADDR", ""),
                        request.headers.get("User-Agent", ""),
                        request.headers.get(HEADER),
                    )
                except Exception:
                    # Status tracking must never break a photo request.
                    logger.warning("Frame status not recorded", exc_info=True)
        return self.get_response(request)
