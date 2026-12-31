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
    What the user may do comes from ``roles``; the one in use is ``admin``.
    Django's own ``groups`` and ``user_permissions`` come with the base class
    and stay in the table, unused.
    """

    # A user is found by this id, so it must be unique, which the shared base
    # does not enforce.
    external_id = models.CharField(
        max_length=16, unique=True, default=generate_external_id
    )

    # What the user may do. Django's group and permission tables are not used
    # for this: a role has a public id and a fixed name of its own.
    roles = models.ManyToManyField("accounts.Role", blank=True, related_name="users")

    class JSONAPIMeta:
        # The resource type a relationship to a user names.
        resource_name = "users"

    class Meta(AbstractUser.Meta):
        swappable = "AUTH_USER_MODEL"
        db_table = "user"


class Role(ModelBase):
    """A role: a named set of what a user may do.

    The names are fixed in code (``admin`` is the one in use). A role has the
    16-character ``external_id`` the API shows, like every other resource. It
    is not a Django group: a group has no public id and cannot be swapped, so
    roles are a model of this app and a user holds them through ``User.roles``.
    """

    name = models.CharField(max_length=50, unique=True)
    external_id = models.CharField(
        max_length=16, unique=True, default=generate_external_id
    )

    class JSONAPIMeta:
        # The resource type a relationship to a role names.
        resource_name = "roles"

    class Meta:
        db_table = "role"
