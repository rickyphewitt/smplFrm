"""Who may take part in first-run setup, and how often.

Setup has three writes. The first (trade the setup code for a grant) is open to
anyone while no administrator exists. The second (make the first account) is
open only to a holder of a grant. The third (set that account's password) is
open to the holder of a grant, or to a logged-in user for their own password.

A grant is a cookie, like a session, but it is not one: it does not log anyone
in and it opens nothing but these writes. It counts only while no administrator
exists, so a grant left over from a finished setup is as good as none.

Answers on these routes:

- the first and second write answer 403 when the caller may not make them;
- the third is a route for logged-in users, so with neither a grant nor a
  session it answers 401, like any other such route.
"""

from django.conf import settings
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission
from rest_framework.throttling import BaseThrottle

from smplfrm import login_lock
from smplfrm.jsonapi.exceptions import AuthenticationRequiredError, SetupRequiredError
from smplfrm.models import LoginSession
from smplfrm.services.setup_service import SetupService, seconds_until
from smplfrm.services.user_service import UserService

SETUP_COOKIE = "smplfrm_setup"


def set_setup_cookie(response, token: str, max_age: int) -> None:
    """Puts the grant cookie on a response.

    Like the other cookies it is Secure when the configured address is https,
    not by the scheme of this request.
    """
    response.set_cookie(
        SETUP_COOKIE,
        token,
        max_age=max_age,
        path="/",
        secure=settings.SMPL_FRM_PROTOCOL.startswith("https"),
        httponly=True,
        samesite="Lax",
    )


def clear_setup_cookie(response) -> None:
    """Tells the browser to drop the grant cookie."""
    set_setup_cookie(response, "", 0)


def held_grant(request):
    """The caller's grant, or None.

    A grant counts only while setup is open. The answer is kept on the
    request, so several checks of one request read the database once.
    """
    if not hasattr(request, "_setup_grant"):
        grant = SetupService.find_grant(request.COOKIES.get(SETUP_COOKIE))
        if grant is not None and UserService.admin_exists():
            grant = None
        request._setup_grant = grant
    return request._setup_grant


class SetupIsOpen(BasePermission):
    """Setup is closed once an administrator who can log in exists."""

    def has_permission(self, request, view):
        if UserService.admin_exists():
            raise PermissionDenied("Access denied")
        return True


class SetupGrantHeld(BasePermission):
    """The caller holds a grant that has not run out, while setup is open.

    A missing, wrong or expired grant, and a closed setup, are all the same
    refusal: a caller cannot tell them apart.
    """

    def has_permission(self, request, view):
        if held_grant(request) is None:
            raise PermissionDenied("Access denied")
        return True


class SessionOrGrantRequired(BasePermission):
    """A logged-in user, or the holder of a grant, for the password route.

    With neither, the answer is 401: ``setup_required`` while no administrator
    exists, else ``authentication_required``.
    """

    def has_permission(self, request, view):
        if isinstance(request.auth, LoginSession) or held_grant(request) is not None:
            return True
        raise (
            AuthenticationRequiredError()
            if UserService.admin_exists()
            else (SetupRequiredError())
        )


class OwnPasswordRecord(BasePermission):
    """The password in the address is the caller's own.

    For a logged-in user that is their own id. For a grant it is the id of the
    account the grant made; a grant that has made none yet, or whose account
    was replaced, has no own id, so every id is refused. An id that does not
    exist is refused the same way, so ids cannot be found out.
    """

    def has_permission(self, request, view):
        owner = (
            request.user
            if isinstance(request.auth, LoginSession)
            else held_grant(request).user
        )
        if owner is None or owner.external_id != view.kwargs["external_id"]:
            raise PermissionDenied("Access denied")
        return True


class SetupLockThrottle(BaseThrottle):
    """Refuses the setup code route while it is locked after wrong codes."""

    def allow_request(self, request, view):
        self._wait = SetupService().lock_seconds_left()
        return self._wait == 0

    def wait(self):
        return self._wait


class GrantCallsThrottle(BaseThrottle):
    """Counts a call of the caller's grant, and refuses it past the limit.

    Does nothing when the caller acts as a logged-in user: the count belongs
    to the grant.
    """

    def allow_request(self, request, view):
        self._wait = None
        if isinstance(request.auth, LoginSession):
            return True
        grant = held_grant(request)
        if grant is None or SetupService.count_call(grant):
            return True
        self._wait = seconds_until(grant.expires_at)
        return False

    def wait(self):
        return self._wait


class UsernameLockThrottle(BaseThrottle):
    """Refuses a password change while the user's name is locked.

    The check runs before the body is read, so a right password does not get
    past a lock. Does nothing for a grant: no wrong password can be sent there.
    """

    def allow_request(self, request, view):
        self._wait = 0
        if isinstance(request.auth, LoginSession):
            self._wait = login_lock.seconds_left(request.user.username)
        return self._wait == 0

    def wait(self):
        return self._wait
