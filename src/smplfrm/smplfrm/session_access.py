"""Who is calling a session route, and whether the write is allowed.

The routes that log in, log out and list or end sessions share these rules:

1. The caller is found from the ``smplfrm_session`` cookie.
2. A write must carry the CSRF token and come from the configured address.
3. A caller with no session gets a 401 that says how to continue: set up the
   first account, or log in.

Only the session routes use this module. Every other route answers as it did
before sessions existed.
"""

import logging

from django.conf import settings
from django.db import DatabaseError
from django.middleware.csrf import CsrfViewMiddleware, get_token
from django.utils.cache import patch_cache_control
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import (
    MethodNotAllowed,
    PermissionDenied,
    UnsupportedMediaType,
)
from rest_framework.permissions import SAFE_METHODS, BasePermission

from smplfrm.jsonapi import StrictQueryMixin
from smplfrm.jsonapi.exceptions import (
    AuthenticationRequiredError,
    CsrfFailedError,
    InvalidQueryParameterError,
    ServiceUnavailableError,
    SetupRequiredError,
)
from smplfrm.models import LoginSession
from smplfrm.services.session_service import SessionService
from smplfrm.services.user_service import UserService

logger = logging.getLogger(__name__)

SESSION_COOKIE = "smplfrm_session"
AUTHENTICATE_HEADER = 'Session realm="smplfrm"'
WRONG_ORIGIN_DETAIL = (
    "This address does not match the server's address setting. "
    "Open the address you set up."
)
THROTTLED_DETAIL = "Request was throttled."


def set_session_cookie(response, token: str, max_age: int) -> None:
    """Puts the session cookie on a response.

    The cookie is Secure when the configured address is https, not by the
    scheme of this request: behind a TLS proxy the app is reached over http.
    """
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=max_age,
        path="/",
        secure=settings.SMPL_FRM_PROTOCOL.startswith("https"),
        httponly=True,
        samesite="Lax",
    )


def clear_session_cookie(response) -> None:
    """Tells the browser to drop the session cookie."""
    set_session_cookie(response, "", 0)


class LoginSessionAuthentication(BaseAuthentication):
    """Finds the session named by the cookie and the user it belongs to.

    A request with no cookie is anonymous. A cookie that names no live
    session is also anonymous, and the answer clears it. A used session has
    its last use written.
    """

    def authenticate_header(self, request):
        return AUTHENTICATE_HEADER

    def authenticate(self, request):
        token = request.COOKIES.get(SESSION_COOKIE)
        if not token:
            return None
        service = SessionService()
        try:
            session = service.find(token)
            if session is None:
                request.session_cookie_unknown = True
                return None
            service.record_use(
                session,
                request.META.get("REMOTE_ADDR", ""),
                request.headers.get("User-Agent", ""),
            )
        except DatabaseError as e:
            # The caller cannot be checked, so the request is refused, never
            # let through.
            logger.error("Session lookup failed", exc_info=True)
            raise ServiceUnavailableError() from e
        return session.user, session


class SessionRequired(BasePermission):
    """The caller must hold a live session.

    Without one the answer is 401. It says ``setup_required`` while no
    administrator account exists, else ``authentication_required``.
    """

    def has_permission(self, request, view):
        if isinstance(request.auth, LoginSession):
            return True
        try:
            admin_exists = UserService.admin_exists()
        except DatabaseError as e:
            logger.error("Administrator lookup failed", exc_info=True)
            raise ServiceUnavailableError() from e
        raise AuthenticationRequiredError() if admin_exists else SetupRequiredError()


class AdminRequired(BasePermission):
    """The caller's user must hold the permission to administer smplFrm. Put it
    after ``SessionRequired``, which makes sure there is a user."""

    def has_permission(self, request, view):
        if UserService.is_admin(request.user):
            return True
        raise PermissionDenied("Access denied")


class _TokenCheck(CsrfViewMiddleware):
    """Django's CSRF token check, answering with its reason instead of a page."""

    def _reject(self, request, reason):
        return reason


class CsrfChecked(BasePermission):
    """A write must name the address people open and carry the CSRF token.

    The ``Origin`` header, when the browser sends one, must be the configured
    address. A wrong address decides the answer even when the token is also
    missing, because no reload fixes it. A script sends no ``Origin`` header
    and is checked on the token alone.
    """

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        origin = request.META.get("HTTP_ORIGIN")
        if origin is not None and origin != settings.SMPL_FRM_ORIGIN:
            raise CsrfFailedError(detail=WRONG_ORIGIN_DETAIL)
        django_request = request._request
        check = _TokenCheck(lambda _request: None)
        check.process_request(django_request)
        if check.process_view(django_request, None, (), {}) is not None:
            raise CsrfFailedError()
        return True


class SessionRouteMixin(StrictQueryMixin):
    """Rules every session route shares, for a view or a viewset.

    Checks run in this order: method (405), query (400), media type (415, 406),
    caller (401), CSRF (403), the view's own scope, throttle (429), body.
    """

    authentication_classes = [LoginSessionAuthentication]

    def initial(self, request, *args, **kwargs):
        name = request.method.lower()
        if name not in self.http_method_names or getattr(self, name, None) is None:
            raise MethodNotAllowed(request.method)
        super().initial(request, *args, **kwargs)

    def perform_content_negotiation(self, request, force=False):
        """Refuses a body in a media type the route does not read, up front.

        DRF reads the body only when the view first asks for it, which is
        after the caller and the CSRF token are checked.
        """
        result = super().perform_content_negotiation(request, force)
        # force is set only when an answer is being built after a failure.
        has_body = int(request.META.get("CONTENT_LENGTH") or 0) > 0
        if (
            not force
            and has_body
            and request.negotiator.select_parser(request, request.parsers) is None
        ):
            raise UnsupportedMediaType(request.content_type)
        return result

    def _validate_query_params(self, request):
        """Rejects every filter[...] parameter: none is approved on these routes."""
        for param in request.query_params:
            if param.startswith("filter[") and param.endswith("]"):
                raise InvalidQueryParameterError(param)
        super()._validate_query_params(request)

    def handle_exception(self, exc):
        if isinstance(exc, DatabaseError):
            # The request cannot be checked or carried out, so it is refused.
            logger.error("Database error on a session route", exc_info=exc)
            exc = ServiceUnavailableError()
        response = super().handle_exception(exc)
        if isinstance(exc, AuthenticationRequiredError):
            response["WWW-Authenticate"] = AUTHENTICATE_HEADER
            # Reading the token makes Django send the CSRF cookie, so a script
            # that gets this 401 can log in with it.
            get_token(self.request)
        if response.status_code == 429:
            # DRF adds the wait time to the text; it is in Retry-After.
            response.data["errors"][0]["detail"] = THROTTLED_DETAIL
        return response

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        patch_cache_control(response, no_store=True)
        if (
            response.status_code == 401
            and getattr(request, "session_cookie_unknown", False)
            and SESSION_COOKIE not in response.cookies
        ):
            # The cookie names no live session: tell the browser to drop it.
            clear_session_cookie(response)
        return response


__all__ = [
    "AUTHENTICATE_HEADER",
    "SESSION_COOKIE",
    "AdminRequired",
    "CsrfChecked",
    "LoginSessionAuthentication",
    "SessionRequired",
    "SessionRouteMixin",
    "clear_session_cookie",
    "set_session_cookie",
]
