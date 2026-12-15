"""Lets DRF see the frame that ``FrameMiddleware`` found from its cookie.

Kept apart from ``access.py`` because DRF imports authentication classes
while it is still loading, before the JSON:API error classes can be
imported.
"""

from django.contrib.auth.models import AnonymousUser
from rest_framework.authentication import BaseAuthentication


class FrameAuthentication(BaseAuthentication):
    """Returns ``(AnonymousUser, frame)`` for a request from a known frame.

    ``request.auth`` is the frame and ``request.user`` stays anonymous, so
    the anonymous throttle still counts frame requests.
    """

    def authenticate(self, request):
        frame = getattr(request._request, "frame", None)
        if frame is None:
            return None
        return (AnonymousUser(), frame)
