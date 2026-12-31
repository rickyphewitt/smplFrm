"""Role API views: list the roles and read one.

- GET /roles - every role. Only an administrator may ask.
- GET /roles/{id} - one role. Only an administrator may ask.

Roles are fixed in code, so there is no way to make, change or remove one: every
other method answers 405. An id that does not exist answers 403, so a caller
cannot tell which ids exist.
"""

from django.http import Http404
from rest_framework import mixins, viewsets
from rest_framework.exceptions import PermissionDenied

from smplfrm.services.role_service import RoleService
from smplfrm.session_access import (
    AdminRoleRequired,
    SessionRequired,
    SessionRouteMixin,
)
from smplfrm.views.serializers.v1.role_serializer import RoleSerializer


class RoleViewSet(
    SessionRouteMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Roles. The router gives the list and one role; every other method
    answers 405."""

    serializer_class = RoleSerializer
    resource_name = "roles"
    lookup_field = "external_id"
    permission_classes = [SessionRequired, AdminRoleRequired]

    @property
    def allowed_query_params(self):
        """Only the list is paged; one role takes no query at all."""
        return {"page[number]"} if self.action == "list" else set()

    def get_queryset(self):
        return RoleService().list()

    def get_object(self):
        """Return 403 instead of 404 to prevent resource enumeration."""
        try:
            return super().get_object()
        except Http404:
            raise PermissionDenied("Access denied")
