"""The user model.

Django lets a project replace its user model, but only before the first
migration of the project's apps that point at it, because the tables are tied
to the model. This app exists to hold that model from its first migration on.
"""

from django.contrib.auth.models import AbstractUser, Group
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


class Role(ModelBase):
    """The public identity of a role.

    A role is a Django group, which is how Django stores who may do what, and
    that stays so. A group has no public id of its own and Django cannot swap
    the group model, so this row sits beside it, one for one, and holds the
    16-character ``external_id`` the API shows. Django's guide for storing more
    about a model it owns is a model with a one-to-one link (its "profile"
    pattern); it describes that for users, and it is used here the same way for
    groups.
    """

    group = models.OneToOneField(Group, on_delete=models.CASCADE, related_name="role")
    external_id = models.CharField(
        max_length=16, unique=True, default=generate_external_id
    )

    class JSONAPIMeta:
        # The resource type a relationship to a role names.
        resource_name = "roles"

    class Meta:
        db_table = "role"
