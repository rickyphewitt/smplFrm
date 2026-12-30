from django.conf import settings
from django.db import models

from smplfrm.models.base import ModelBase


class UserProfile(ModelBase):
    """The public id of a user.

    Django's own user table has no ``external_id``, and the API never shows a
    database key. This row, one per user, holds the 16-character id that
    relationships and routes use to name that user. It holds nothing else:
    roles are Django groups.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile"
    )

    class JSONAPIMeta:
        # The resource type a relationship to a user names.
        resource_name = "users"

    class Meta:
        db_table = "user_profile"
