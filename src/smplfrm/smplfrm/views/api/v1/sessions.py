"""Session API views: log in, log out, list sessions and end one.

- POST /login - trade a user name and password for a session cookie
- POST /logout - end the caller's session
- GET /sessions - the caller's own live sessions, which is also how a page
  learns whether it is logged in: 200 when it is, 401 when it is not
- DELETE /sessions/{id} - end one of the caller's own sessions

A user only ever sees and ends their own sessions. An id that does not exist
and an id that belongs to someone else both answer 403, so a caller cannot
tell which ids exist.
"""

import logging

from django.db import DatabaseError
from django.http import Http404
from django.middleware.csrf import rotate_token
from rest_framework import mixins, status, viewsets
from rest_framework.exceptions import PermissionDenied, Throttled
from rest_framework.response import Response
from rest_framework.views import APIView

from smplfrm.jsonapi.exceptions import (
    BadRequestError,
    InvalidCredentialsError,
    ServiceUnavailableError,
)
from smplfrm import login_lock
from smplfrm.services.session_service import SessionService, cookie_max_age
from smplfrm.services.user_service import UserService
from smplfrm.session_access import (
    SESSION_COOKIE,
    CsrfChecked,
    SessionRequired,
    SessionRouteMixin,
    clear_session_cookie,
    set_session_cookie,
)
from smplfrm.throttles import (
    GlobalAnonThrottle,
    GlobalAuthenticatedThrottle,
    LoginBucketThrottle,
)
from smplfrm.views.serializers.v1.session_serializer import (
    LoginSerializer,
    SessionSerializer,
)


logger = logging.getLogger(__name__)


class LoginView(SessionRouteMixin, APIView):
    """POST /login: any caller may try; a right name and password makes a session.

    Every reason for a refusal gives the same 401, so the answer never says
    whether the name or the password was wrong.
    """

    resource_name = "sessions"
    # The view checks the type itself, to answer with a stable 400 instead of
    # the generic 409.
    defer_type_validation = True
    permission_classes = [CsrfChecked]
    throttle_classes = [
        GlobalAnonThrottle,
        GlobalAuthenticatedThrottle,
        LoginBucketThrottle,
    ]

    def post(self, request):
        LoginSerializer.check_members(request.data)
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        username = serializer.validated_data["username"]
        locked_for = login_lock.seconds_left(username)
        if locked_for:
            # Even the right password is refused while the name is locked.
            raise Throttled(wait=locked_for)
        try:
            user = UserService.check_credentials(
                username,
                # Spaces around a password are dropped everywhere in the API.
                serializer.validated_data["password"].strip(),
            )
            if user is None:
                login_lock.record_failure(username)
                raise InvalidCredentialsError()
            login_lock.clear_failures(username)
            session = SessionService().create(
                {
                    "user": user,
                    "ip": request.META.get("REMOTE_ADDR", ""),
                    "user_agent": request.headers.get("User-Agent", ""),
                    "replacing_token": request.COOKIES.get(SESSION_COOKIE),
                }
            )
        except DatabaseError as e:
            # The login cannot be checked, so it is refused, never let through.
            logger.error("Login failed", exc_info=True)
            raise ServiceUnavailableError() from e
        # A new login gets a new CSRF value, so a token seen before login
        # cannot be used after it.
        rotate_token(request._request)
        response = Response(
            SessionSerializer(session, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )
        set_session_cookie(response, session.cookie_value, cookie_max_age(session))
        return response


class LogoutView(SessionRouteMixin, APIView):
    """POST /logout: ends the caller's session and clears its cookie."""

    resource_name = "sessions"
    permission_classes = [SessionRequired, CsrfChecked]

    def post(self, request):
        if int(request.META.get("CONTENT_LENGTH") or 0) > 0:
            raise BadRequestError(
                detail="This route takes no request body.", code="validation_error"
            )
        SessionService().delete(request.auth.external_id)
        response = Response(status=status.HTTP_204_NO_CONTENT)
        clear_session_cookie(response)
        return response


class SessionViewSet(
    SessionRouteMixin,
    mixins.ListModelMixin,
    viewsets.GenericViewSet,
):
    """The caller's own sessions.

    The router gives the list and the delete of one session only; every other
    method answers 405.
    """

    serializer_class = SessionSerializer
    resource_name = "sessions"
    lookup_field = "external_id"
    permission_classes = [SessionRequired, CsrfChecked]

    @property
    def allowed_query_params(self):
        """Only the list is paged; ending a session takes no query at all."""
        return {"page[number]"} if self.action == "list" else set()

    def get_queryset(self):
        return SessionService().list_for(self.request.user, self.request.auth)

    def get_object(self):
        """Return 403 instead of 404 to prevent resource enumeration."""
        try:
            return super().get_object()
        except Http404:
            raise PermissionDenied("Access denied")

    def destroy(self, request, *args, **kwargs):
        """Ends one session. Ending the caller's own is a logout, so its
        cookie is cleared too."""
        session = self.get_object()
        own = session.pk == request.auth.pk
        SessionService().delete(session.external_id)
        response = Response(status=status.HTTP_204_NO_CONTENT)
        if own:
            clear_session_cookie(response)
        return response
