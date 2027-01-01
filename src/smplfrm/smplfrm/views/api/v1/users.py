"""User API views: list, read and make users.

- GET /users - every user. Only an administrator may ask.
- GET /users/{id} - one user: your own, or any when you are an administrator
- POST /users - make the first account, with no password yet. Only the holder
  of the setup cookie may ask, and only while setup is open. No other route makes
  a user.

An id that does not exist and an id the caller may not read both answer 403, so
a caller cannot tell which ids exist.
"""

from django.http import Http404
from rest_framework import mixins, status, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from smplfrm.services.user_service import UserService
from smplfrm.session_access import (
    AdminRequired,
    CsrfChecked,
    SessionRequired,
    SessionRouteMixin,
)
from smplfrm.setup_access import SetupCallsThrottle, SetupCookieHeld, held_setup
from smplfrm.throttles import GlobalAnonThrottle, GlobalAuthenticatedThrottle
from smplfrm.views.serializers.v1.request_fields import (
    check_resource_type,
    reject_unknown_members,
)
from smplfrm.views.serializers.v1.user_serializer import (
    UserCreateSerializer,
    UserSerializer,
)


class UserViewSet(
    SessionRouteMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Users. The router gives the list, one user and the first-account write;
    every other method answers 405."""

    serializer_class = UserSerializer
    resource_name = "users"
    lookup_field = "external_id"
    defer_type_validation = True

    @property
    def allowed_query_params(self):
        """Only the list is paged; the other routes take no query at all."""
        return {"page[number]"} if self.action == "list" else set()

    def get_permissions(self):
        if self.action == "create":
            return [CsrfChecked(), SetupCookieHeld()]
        if self.action == "list":
            return [SessionRequired(), AdminRequired()]
        return [SessionRequired()]

    def get_throttles(self):
        throttles = [GlobalAnonThrottle(), GlobalAuthenticatedThrottle()]
        if self.action == "create":
            throttles.append(SetupCallsThrottle())
        return throttles

    def get_queryset(self):
        users = UserService().list()
        if self.action != "list" and not UserService.is_admin(self.request.user):
            # Someone who is not an administrator can read only themselves.
            users = users.filter(pk=self.request.user.pk)
        return UserService.with_groups(users)

    def get_object(self):
        """Return 403 instead of 404 to prevent resource enumeration."""
        try:
            return super().get_object()
        except Http404:
            raise PermissionDenied("Access denied")

    def create(self, request, *args, **kwargs):
        check_resource_type(request.data, "users")
        reject_unknown_members(request.data, {"type", "username"})
        serializer = UserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        service = UserService()
        user = service.create_first_admin(
            serializer.validated_data["username"], held_setup(request)
        )
        # Read again, so the groups come the same way as in the list.
        user = UserService.with_groups(service.list(pk=user.pk)).get()
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)
