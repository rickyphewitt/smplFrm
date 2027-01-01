"""JSON:API serializers for users.

One serializer shapes a user in the list, in the detail and in the answer that
creates the first account, so the three always agree. It shows the user name
and the names of the groups the user is in. It never shows a password, a hash,
the email column, the last login or whether the account is switched on.
"""

from django.contrib.auth import get_user_model
from rest_framework import serializers as drf_serializers
from rest_framework_json_api import serializers

from smplfrm.views.serializers.v1.request_fields import StrictTextField

User = get_user_model()


class UserSerializer(serializers.ModelSerializer):
    """A user as the API shows it.

    The queryset needs ``UserService.with_groups`` so the groups are read in one
    query.
    """

    id = serializers.CharField(source="external_id", read_only=True)
    groups = serializers.SerializerMethodField()

    class Meta:
        model = User
        resource_name = "users"
        fields = ["id", "username", "groups"]
        read_only_fields = fields

    def get_groups(self, user):
        """The names of the user's groups, in order."""
        return [group.name for group in user.groups.all()]

    included_serializers = {}

    class JSONAPIMeta:
        included_resources = []


class UserCreateSerializer(drf_serializers.Serializer):
    """The body that makes the first user: an email address, and no group.

    The address is not trimmed: spaces around it make it a value that is not
    an email address, and the answer says so.
    """

    username = StrictTextField()
