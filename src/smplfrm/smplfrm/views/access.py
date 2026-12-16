"""Who may call each API route.

Every ``/api/v1`` view declares exactly one access scope from this module:

- ``DisplayAccess``: what a frame needs to show photos (image list, image
  file, image metadata).
- ``FrameSelfAccess``: a frame reading its own state.
- ``AdminAccess``: everything else (settings, library, filters, plugins,
  tasks, frames).

A test lists every route and fails when one has no scope. Future user login
changes only ``AdminAccess``; no route or model has to change.

Which frame sent a request is found by ``FrameMiddleware`` and handed to
DRF by ``FrameAuthentication`` (``frame_authentication.py``).
"""

from rest_framework.permissions import BasePermission

from smplfrm.jsonapi.exceptions import BadRequestError, JsonApiError


class FrameNotRegisteredError(JsonApiError):
    """No cookie, or a cookie for a frame that no longer exists."""

    status_code = 401
    default_code = "frame_not_registered"
    default_detail = "This frame is not registered"


class AccessScope(BasePermission):
    """Base class of the access scopes; the route test looks for it."""


class DisplayAccess(AccessScope):
    """Routes a frame uses to show photos.

    shortcut: allows every caller until pairing ships; it will then require
    an active (paired) frame.
    """

    def has_permission(self, request, view):
        return True


class FrameSelfAccess(AccessScope):
    """A frame reading its own records, and nothing else.

    No cookie answers 401. A list must name the cookie's frame in
    ``filter[frame]``: a missing filter answers 400, another frame's id
    answers 403, the same as an unknown id, so a frame cannot learn which
    ids exist. Detail routes only see the cookie's own records (the view's
    queryset), so another frame's record answers 403 too.
    """

    message = "Access denied"

    def has_permission(self, request, view):
        frame = getattr(request._request, "frame", None)
        if frame is None:
            raise FrameNotRegisteredError()
        if view.action != "list":
            return True
        named = request.query_params.get("filter[frame]")
        if named is None:
            raise BadRequestError(
                detail="filter[frame] is required", code="filter_required"
            )
        return named == frame.external_id


class AdminAccess(AccessScope):
    """Settings and management routes.

    Allows every caller until user login exists; it will then require a
    signed-in admin.
    """

    def has_permission(self, request, view):
        return True
