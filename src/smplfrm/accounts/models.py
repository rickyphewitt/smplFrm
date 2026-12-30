"""The user model.

Django lets a project replace its user model, but only before the first
migration of the project's apps that point at it, because the tables are tied
to the model. This app exists to hold that model from its first migration on.
"""

from django.contrib.auth.models import AbstractUser
from django.db import models

from smplfrm.models.base import ModelBase, generate_external_id


class User(ModelBase, AbstractUser):
    """A person who can log in.

    Like every other model it carries a 16-character ``external_id``, which is
    the only id the API shows; the database key never leaves the server. The
    user name is the email address (``username`` keeps Django's field name).
    Roles are Django groups; the one in use is ``admin``.
    """

    # A user is found by this id, so it must be unique, which the shared base
    # does not enforce.
    external_id = models.CharField(
        max_length=16, unique=True, default=generate_external_id
    )

    class JSONAPIMeta:
        # The resource type a relationship to a user names.
        resource_name = "users"

    class Meta(AbstractUser.Meta):
        swappable = "AUTH_USER_MODEL"
        db_table = "user"
