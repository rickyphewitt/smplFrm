"""Who may sign in: password checks, the administrator role and user ids.

Users are Django's own ``auth.User`` rows; roles are Django groups. The one
role in use is the group named ``admin``.
"""

import logging
from typing import Optional

from django.contrib.auth import authenticate
from django.contrib.auth.hashers import UNUSABLE_PASSWORD_PREFIX
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from smplfrm.models import UserProfile

logger = logging.getLogger(__name__)

ADMIN_GROUP = "admin"

# A user name is an email address. 150 is the width of Django's own username
# column, so a longer value cannot name any stored user and is refused
# without a lookup.
MAX_USERNAME_LENGTH = 150
# A longer password is refused without hashing it, so a request cannot make
# the server spend time on a huge value.
MAX_PASSWORD_LENGTH = 256


class AccountService:
    """Reads and checks accounts. It never creates or changes one."""

    @staticmethod
    def admin_exists() -> bool:
        """Whether an administrator who can log in exists.

        That is an active user in the ``admin`` group whose password is usable.
        An account created without a password yet does not count, so a
        first-run setup that stopped half way can be run again. An account
        that is switched off does not count either: it cannot log in.
        """
        return (
            User.objects.filter(groups__name=ADMIN_GROUP, is_active=True)
            .exclude(password__startswith=UNUSABLE_PASSWORD_PREFIX)
            .exists()
        )

    @staticmethod
    def check_credentials(username: str, password: str) -> Optional[User]:
        """The active user with this name and password, or None.

        The name must be an email address, compared lower-cased. A value that
        fails that rule never matches, even when a user with that name exists.
        A password check is also run for a name that cannot match, so the time
        a refusal takes does not tell the reasons apart.
        """
        username = username.lower()
        if len(username) > MAX_USERNAME_LENGTH or len(password) > MAX_PASSWORD_LENGTH:
            return None
        try:
            validate_email(username)
        except ValidationError:
            User().set_password(password)
            return None
        return authenticate(username=username, password=password)

    @staticmethod
    def public_id(user: User) -> str:
        """The 16-character id the API uses for this user."""
        return UserProfile.objects.get_or_create(user=user)[0].external_id
