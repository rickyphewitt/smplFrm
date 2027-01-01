"""Who may take part in first-run setup, and how often.

Setup has three writes. The first (trade the setup code for the setup cookie)
is open to anyone while no administrator exists. The second (make the first
account) is open only to a holder of the cookie. The third (set that account's
password) is open to the holder of the cookie, or to a logged-in user for their
own password.

The cookie is signed and names the setup row; it is not a session. It does not
log anyone in and it opens nothing but these writes. It counts only while no
administrator exists and while the setup it names still exists, so a cookie left
over from a finished setup opens nothing.

Answers on these routes:

- the first and second write answer 403 when the caller may not make them;
- the third is a route for logged-in users, so with neither the cookie nor a
  session it answers 401, like any other such route. The exception is a
  caller whose cookie is good but whose setup is over (another browser
  finished it, or the server started again): that caller answers 403, because
  it did take part in a setup and may not go on.
"""

from django.conf import settings
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission
from rest_framework.throttling import BaseThrottle

from smplfrm import login_lock
from smplfrm.jsonapi.exceptions import AuthenticationRequiredError, SetupRequiredError
from smplfrm.models import LoginSession
from smplfrm.services.setup_service import SetupService
from smplfrm.services.user_service import UserService

SETUP_COOKIE = "smplfrm_setup"


def set_setup_cookie(response, value: str, max_age: int) -> None:
    """Puts the setup cookie on a response.

    Like the other cookies it is Secure when the configured address is https,
    not by the scheme of this request.
    """
    response.set_cookie(
        SETUP_COOKIE,
        value,
        max_age=max_age,
        path="/",
        secure=settings.SMPL_FRM_PROTOCOL.startswith("https"),
        httponly=True,
        samesite="Lax",
    )


def clear_setup_cookie(response) -> None:
    """Tells the browser to drop the setup cookie."""
    set_setup_cookie(response, "", 0)


def held_setup(request):
    """The setup row the caller's cookie names, or None.

    The cookie counts only while setup is open. The answer is kept on the
    request, so several checks of one request read the database once.
    """
    if not hasattr(request, "_held_setup"):
        setup = SetupService.find_setup(request.COOKIES.get(SETUP_COOKIE))
        if setup is not None and UserService.admin_exists():
            setup = None
        request._held_setup = setup
    return request._held_setup


class SetupIsOpen(BasePermission):
    """Setup is closed once an administrator who can log in exists."""

    def has_permission(self, request, view):
        if UserService.admin_exists():
            raise PermissionDenied("Access denied")
        return True


class SetupCookieHeld(BasePermission):
    """The caller holds a setup cookie that is good, while setup is open.

    A missing, unsigned, old or altered cookie, a cookie of a setup that has
    ended, and a closed setup are all the same refusal: a caller cannot tell
    them apart.
    """

    def has_permission(self, request, view):
        if held_setup(request) is None:
            raise PermissionDenied("Access denied")
        return True


class SessionOrSetupRequired(BasePermission):
    """A logged-in user, or the holder of the setup cookie, for the password
    route.

    With neither, the answer is 401: ``setup_required`` while no administrator
    exists, else ``authentication_required``. A cookie that this server signed
    and that is still young, but whose setup is over, answers 403 instead. A
    cookie that is missing, unsigned, altered or too old counts as none.
    """

    def has_permission(self, request, view):
        if isinstance(request.auth, LoginSession) or held_setup(request) is not None:
            return True
        if SetupService.signed_setup_id(request.COOKIES.get(SETUP_COOKIE)):
            raise PermissionDenied("Access denied")
        raise (
            AuthenticationRequiredError()
            if UserService.admin_exists()
            else (SetupRequiredError())
        )


class OwnPasswordRecord(BasePermission):
    """The password in the address is the caller's own.

    For a logged-in user that is their own id. For the setup cookie it is the
    id of the account step 2 made; a setup that has made none yet, or whose
    account was replaced, has no own id, so every id is refused. An id that does
    not exist is refused the same way, so ids cannot be found out.
    """

    def has_permission(self, request, view):
        owner = (
            request.user
            if isinstance(request.auth, LoginSession)
            else held_setup(request).pending_user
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


class SetupCallsThrottle(BaseThrottle):
    """Counts a call of the setup, and refuses it past the limit.

    The count is for the whole setup and not for one cookie. It starts over
    when the right setup code is entered again, and otherwise has no end short
    of the setup finishing or the server starting again, so the refusal names
    no time to wait.

    Does nothing when the caller acts as a logged-in user: the count belongs
    to the setup.
    """

    def allow_request(self, request, view):
        if isinstance(request.auth, LoginSession):
            return True
        setup = held_setup(request)
        return setup is None or SetupService.count_call(setup)

    def wait(self):
        return None


class UsernameLockThrottle(BaseThrottle):
    """Refuses a password change while the user's name is locked.

    The check runs before the body is read, so a right password does not get
    past a lock. Does nothing for the setup cookie: no wrong password can be
    sent there.
    """

    def allow_request(self, request, view):
        self._wait = 0
        if isinstance(request.auth, LoginSession):
            self._wait = login_lock.seconds_left(request.user.username)
        return self._wait == 0

    def wait(self):
        return self._wait
