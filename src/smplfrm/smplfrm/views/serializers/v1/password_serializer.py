"""JSON:API serializers for passwords.

A password is not an attribute of a user. It is a resource of its own that is
written and never read: the answer to a change has no attributes at all, only
the id (the user's id) and a link to the user.
"""

from dataclasses import dataclass

from django.contrib.auth import get_user_model
from rest_framework import serializers as drf_serializers
from rest_framework_json_api import serializers

from smplfrm.views.serializers.v1.image_metadata_serializer import (
    ExternalIdResourceRelatedField,
)
from smplfrm.views.serializers.v1.request_fields import StrictTextField

User = get_user_model()


@dataclass
class PasswordResource:
    """What the answer to a password change describes: the user's password."""

    user: User

    @property
    def external_id(self) -> str:
        return self.user.external_id

    @property
    def pk(self) -> str:
        return self.user.external_id


class PasswordSerializer(serializers.Serializer):
    """The answer to a password change: an id and the user, nothing else."""

    id = drf_serializers.CharField(source="external_id", read_only=True)
    user = ExternalIdResourceRelatedField(read_only=True, model=User)

    class JSONAPIMeta:
        resource_name = "passwords"


class PasswordRequestSerializer(drf_serializers.Serializer):
    """The body of a password change.

    Neither password is trimmed or checked here: the view does both, in the
    order the API promises. ``current_password`` is left out of the setup case,
    where it is not accepted.
    """

    new_password = StrictTextField(allow_blank=True)
    current_password = StrictTextField(allow_blank=True)

    def __init__(self, *args, with_current=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not with_current:
            del self.fields["current_password"]
