"""Users: look them up, check their passwords, and tell who may log in.

Users are the model in the accounts app. Roles are Django groups; the one in
use is the group named ``admin``. Every other part of the code reads users
through this service.
"""

import logging
from typing import Any, Dict, Optional

from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.hashers import UNUSABLE_PASSWORD_PREFIX
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db.models import QuerySet

from smplfrm.services.base_service import BaseService

logger = logging.getLogger(__name__)

User = get_user_model()

ADMIN_GROUP = "admin"

# A user name is an email address. 150 is the width of the user name column,
# so a longer value cannot name any stored user and is refused without a
# lookup.
MAX_USERNAME_LENGTH = 150
# A longer password is refused without hashing it, so a request cannot make
# the server spend time on a huge value.
MAX_PASSWORD_LENGTH = 256


class UserService(BaseService):
    """Reads, creates and removes users, and checks who may log in."""

    def create(self, data: Dict[str, Any]) -> User:
        """Makes a user.

        Args:
            data: ``username`` (an email address) and optionally ``password``.
                Without a password the account cannot log in.
        """
        return User.objects.create_user(
            username=data["username"].lower(), password=data.get("password")
        )

    def read(self, ext_id: str, deleted: bool = False) -> User:
        """The user with this public id.

        Raises:
            User.DoesNotExist: no user matches
        """
        return User.objects.get(external_id=ext_id, deleted=deleted)

    def list(self, **kwargs) -> QuerySet[User]:
        """Live users matching ``kwargs``, by user name."""
        return User.objects.filter(deleted=False, **kwargs).order_by("username")

    def update(self, entity: User) -> User:
        entity.save()
        return entity

    def delete(self, ext_id: str) -> None:
        """Soft-delete a user: the account is switched off and cannot log in."""
        User.objects.filter(external_id=ext_id, deleted=False).update(
            deleted=True, is_active=False
        )

    def destroy(self, ext_id: str) -> None:
        """Permanently delete a user, with their sessions."""
        User.objects.filter(external_id=ext_id).delete()

    @staticmethod
    def can_log_in(user: User) -> bool:
        """Whether this account may be used: it is switched on and not deleted."""
        return user.is_active and not user.deleted

    @staticmethod
    def admin_exists() -> bool:
        """Whether an administrator who can log in exists.

        That is an active user in the ``admin`` group whose password is usable.
        An account created without a password yet does not count, so a
        first-run setup that stopped half way can be run again. An account
        that is switched off does not count either: it cannot log in.
        """
        return (
            User.objects.filter(groups__name=ADMIN_GROUP, is_active=True, deleted=False)
            .exclude(password__startswith=UNUSABLE_PASSWORD_PREFIX)
            .exists()
        )

    @staticmethod
    def check_credentials(username: str, password: str) -> Optional[User]:
        """The active user with this name and password, or None.

        The name must be an email address, compared lower-cased. A value that
        fails that rule never matches, even when a user with that name exists.
        """
        username = username.lower()
        if len(username) > MAX_USERNAME_LENGTH or len(password) > MAX_PASSWORD_LENGTH:
            return None
        try:
            validate_email(username)
        except ValidationError:
            # Hash the password anyway. A refusal for a name that is not an
            # email would otherwise come back faster than one for a wrong
            # password, and the time would tell a caller which was which.
            User().set_password(password)
            return None
        return authenticate(username=username, password=password)
