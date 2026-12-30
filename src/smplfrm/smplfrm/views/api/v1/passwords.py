"""Password API view: PUT /passwords/{id}.

Sets the password of the user named in the address, in one of two ways:

- A logged-in user changes their own password. The current password is needed
  and counts toward the lock like a wrong login. The change ends every other
  session of the user and gives the caller's session a new cookie value.
- At the end of first-run setup, the holder of a setup grant sets the password
  of the account the grant made. No current password is sent. This finishes
  setup but logs nobody in; a login is a separate step. A frame that belongs to
  the same browser and is waiting for approval becomes active here.

The password is a resource that is written and never read, so only PUT exists.
"""

import logging

from django.db import transaction
from django.middleware.csrf import rotate_token
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from smplfrm import login_lock
from smplfrm.jsonapi.exceptions import (
    BadRequestError,
    CurrentPasswordInvalidError,
    PasswordInvalidError,
)
from smplfrm.models import LoginSession
from smplfrm.services.frame_service import FrameService
from smplfrm.services.session_service import SessionService, cookie_max_age
from smplfrm.services.setup_service import SetupService
from smplfrm.services.user_service import MAX_PASSWORD_LENGTH, UserService
from smplfrm.session_access import (
    CsrfChecked,
    SessionRouteMixin,
    set_session_cookie,
)
from smplfrm.setup_access import (
    GrantCallsThrottle,
    OwnPasswordRecord,
    SessionOrGrantRequired,
    UsernameLockThrottle,
    clear_setup_cookie,
    held_grant,
)
from smplfrm.throttles import GlobalAnonThrottle, GlobalAuthenticatedThrottle
from smplfrm.views.serializers.v1.password_serializer import (
    PasswordRequestSerializer,
    PasswordResource,
    PasswordSerializer,
)
from smplfrm.views.serializers.v1.request_fields import (
    check_resource_type,
    reject_unknown_members,
)

logger = logging.getLogger(__name__)

SAME_PASSWORD_DETAIL = "The new password must differ from the current one."


class PasswordView(SessionRouteMixin, APIView):
    """PUT /passwords/{id}: change a password, or set the first one."""

    resource_name = "passwords"
    # The view checks the type and the id itself, to answer with a stable 400
    # instead of the generic 409.
    defer_type_validation = True
    permission_classes = [SessionOrGrantRequired, CsrfChecked, OwnPasswordRecord]
    throttle_classes = [
        GlobalAnonThrottle,
        GlobalAuthenticatedThrottle,
        UsernameLockThrottle,
        GrantCallsThrottle,
    ]

    def put(self, request, external_id):
        by_session = isinstance(request.auth, LoginSession)
        new_password, current_password = self._read_body(
            request, external_id, by_session
        )
        if by_session:
            return self._change(request, new_password, current_password)
        return self._set_first(request, new_password)

    @staticmethod
    def _read_body(request, external_id, by_session):
        """The new password and, for a logged-in user, the current one, trimmed.

        Checks the shape of the document: the type, the members, the id, and
        the user, which must be the one in the address.

        Raises:
            BadRequestError: the document is not what the route reads
        """
        data = request.data
        check_resource_type(data, "passwords")
        allowed = {"type", "id", "new_password", "user"}
        if by_session:
            allowed.add("current_password")
        reject_unknown_members(data, allowed)
        serializer = PasswordRequestSerializer(data=data, with_current=by_session)
        serializer.is_valid(raise_exception=True)
        if data.get("id") != external_id:
            raise BadRequestError(
                detail="The id must match the URL.",
                code="validation_error",
                pointer="/data/id",
            )
        user = data.get("user", ...)
        if user is ...:
            raise BadRequestError(
                detail="This field is required.",
                code="validation_error",
                pointer="/data/relationships/user",
            )
        if (
            not isinstance(user, dict)
            or user.get("type") != "users"
            or user.get("id") != external_id
        ):
            raise BadRequestError(
                detail="The user must match the id in the URL.",
                code="validation_error",
                pointer="/data/relationships/user",
            )
        values = serializer.validated_data
        # Spaces around a password are dropped everywhere in the API.
        new_password = values["new_password"].strip()
        current_password = values.get("current_password", "").strip()
        if by_session and not current_password:
            raise BadRequestError(
                detail="This field may not be blank.",
                code="validation_error",
                pointer="/data/attributes/current_password",
            )
        return new_password, current_password

    @staticmethod
    def _change(request, new_password, current_password):
        """A logged-in user changes their own password."""
        user, session = request.user, request.auth
        if len(current_password) > MAX_PASSWORD_LENGTH or not user.check_password(
            current_password
        ):
            login_lock.record_failure(user.username)
            raise CurrentPasswordInvalidError()
        login_lock.clear_failures(user.username)
        if new_password == current_password:
            raise PasswordInvalidError(detail=SAME_PASSWORD_DETAIL)
        UserService.check_new_password(new_password, user)
        # One step: if another session cannot be ended, the old password stays.
        with transaction.atomic():
            UserService.set_password(user, new_password)
            SessionService.end_others(user, keep=session)
            cookie = SessionService().renew_cookie(session)
        # The caller keeps the session, with a new cookie value and a new CSRF
        # value, so a copy of the old cookie is useless.
        rotate_token(request._request)
        response = Response(
            PasswordSerializer(PasswordResource(user)).data,
            status=status.HTTP_200_OK,
        )
        set_session_cookie(response, cookie, cookie_max_age(session))
        return response

    @staticmethod
    def _set_first(request, new_password):
        """The holder of a setup grant sets the first password."""
        grant = held_grant(request)
        UserService.check_new_password(new_password, grant.user)
        with transaction.atomic():
            # Read again inside the step: the account may have been replaced by
            # another browser's setup since the grant was checked.
            user = UserService.find_for_update(grant.user_id)
            if user is None:
                raise PermissionDenied("Access denied")
            UserService.set_password(user, new_password)
            SetupService.finish()
            # The browser that finished setup may hold a frame that is waiting
            # for approval. Without this it would land on a pairing card, with
            # nobody able to approve it. A blocked frame stays blocked.
            frame = getattr(request, "frame", None)
            if frame is not None:
                FrameService().approve(frame)
        response = Response(
            PasswordSerializer(PasswordResource(user)).data,
            status=status.HTTP_200_OK,
        )
        clear_setup_cookie(response)
        return response
