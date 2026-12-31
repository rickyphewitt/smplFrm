"""JSON:API serializers for users.

One serializer shapes a user in the list, in the detail and in the answer that
creates the first account, so the three always agree. It shows the user name
and the roles. It never shows a password, a hash, the email column, the last
login or whether the account is switched on.
"""

from django.contrib.auth import get_user_model
from rest_framework import serializers as drf_serializers
from rest_framework_json_api import serializers
from rest_framework_json_api.relations import ResourceRelatedField

from smplfrm.views.serializers.v1.request_fields import StrictTextField

User = get_user_model()


class RoleRelatedField(ResourceRelatedField):
    """A role is a Django group with a ``Role`` row beside it. The id in the API
    is the public id of that row, as for every other resource."""

    def use_pk_only_optimization(self):
        return False

    def to_representation(self, value):
        return {"type": "roles", "id": value.role.external_id}


class UserSerializer(serializers.ModelSerializer):
    """A user as the API shows it.

    The queryset needs ``UserService.with_roles`` so the roles are read in one
    query and only the groups that are roles are shown.
    """

    id = serializers.CharField(source="external_id", read_only=True)
    roles = RoleRelatedField(many=True, read_only=True, source="groups")

    class Meta:
        model = User
        resource_name = "users"
        fields = ["id", "username", "roles"]
        read_only_fields = fields

    included_serializers = {}

    class JSONAPIMeta:
        included_resources = []


class UserCreateSerializer(drf_serializers.Serializer):
    """The body that makes the first user: an email address, and no role.

    The address is not trimmed: spaces around it make it a value that is not
    an email address, and the answer says so.
    """

    username = StrictTextField()
