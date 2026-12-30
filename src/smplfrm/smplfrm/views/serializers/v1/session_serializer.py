"""JSON:API serializers for login sessions.

One serializer shapes a session both in the sessions list and in the answer
to a login, so the two always agree. It never carries the cookie value, its
hash, the user name or the user's roles.
"""

from rest_framework import serializers as drf_serializers
from rest_framework_json_api import serializers

from smplfrm.jsonapi.exceptions import BadRequestError
from smplfrm.models import LoginSession, UserProfile
from smplfrm.views.serializers.v1.image_metadata_serializer import (
    ExternalIdResourceRelatedField,
)

LOGIN_MEMBERS = {"type", "username", "password"}


class SessionSerializer(serializers.ModelSerializer):
    """A login session as the API shows it.

    The queryset needs ``select_related("user__profile")`` so the user's
    public id is read without a query per row.
    """

    id = serializers.CharField(source="external_id", read_only=True)
    user = ExternalIdResourceRelatedField(
        source="user.profile", read_only=True, model=UserProfile
    )

    class Meta:
        model = LoginSession
        resource_name = "sessions"
        fields = ["id", "created", "last_seen", "user_agent", "ip", "user"]
        read_only_fields = fields

    included_serializers = {}

    class JSONAPIMeta:
        included_resources = []


class _StrictTextField(drf_serializers.CharField):
    """A text field that refuses a number, where DRF's would turn it into text.

    A login with ``"password": 12345678`` is a mistake in the caller, not a
    password.
    """

    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class LoginSerializer(drf_serializers.Serializer):
    """The body of a login request: a user name and a password.

    Neither value is trimmed here. The view trims the password the same way
    every password in the API is trimmed, so a password of only spaces is
    refused as a wrong password, not as a missing field.
    """

    username = _StrictTextField(trim_whitespace=False)
    password = _StrictTextField(trim_whitespace=False)

    @staticmethod
    def check_members(data) -> None:
        """Refuses a document of another type or with members it does not use.

        Raises:
            BadRequestError: the type is not ``sessions``, or a member other
                than the user name and password was sent
        """
        if data.get("type") != "sessions":
            raise BadRequestError(
                detail="The resource type must be sessions.", code="validation_error"
            )
        if set(data) - LOGIN_MEMBERS:
            raise BadRequestError(
                detail="The request has a member this route does not accept.",
                code="validation_error",
            )
