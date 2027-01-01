"""Setup API view: POST /setups.

First step of first-run setup. A person who read the setup code in the server's
log sends it here and gets the setup cookie, which lets the same browser make the
first account (POST /users) and set its password (PUT /passwords/{id}). This
route makes no user and no login.

While an administrator who can log in exists, setup is closed and every call
answers 403.
"""

from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from smplfrm.jsonapi.exceptions import SetupCodeInvalidError
from smplfrm.services.setup_service import COOKIE_LIFETIME, SetupService
from smplfrm.session_access import CsrfChecked, SessionRouteMixin
from smplfrm.setup_access import SetupIsOpen, SetupLockThrottle, set_setup_cookie
from smplfrm.throttles import GlobalAnonThrottle, GlobalAuthenticatedThrottle
from smplfrm.views.serializers.v1.request_fields import (
    check_resource_type,
    reject_unknown_members,
)
from smplfrm.views.serializers.v1.setup_serializer import (
    SetupRequestSerializer,
    SetupSerializer,
)


class SetupView(SessionRouteMixin, APIView):
    """POST /setups: trade the setup code for the setup cookie."""

    resource_name = "setups"
    # The view checks the type itself, to answer with a stable 400 instead of
    # the generic 409.
    defer_type_validation = True
    permission_classes = [CsrfChecked, SetupIsOpen]
    throttle_classes = [
        GlobalAnonThrottle,
        GlobalAuthenticatedThrottle,
        SetupLockThrottle,
    ]

    def post(self, request):
        check_resource_type(request.data, "setups")
        reject_unknown_members(request.data, {"type", "setup_code"})
        serializer = SetupRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        setup = SetupService().redeem(serializer.validated_data["setup_code"])
        if setup is None:
            raise SetupCodeInvalidError()
        # The cookie is signed with its time, so this is when it stops working.
        setup.expires_at = timezone.now() + COOKIE_LIFETIME
        response = Response(SetupSerializer(setup).data, status=status.HTTP_201_CREATED)
        set_setup_cookie(
            response,
            SetupService.sign_cookie(setup),
            int(COOKIE_LIFETIME.total_seconds()),
        )
        return response
