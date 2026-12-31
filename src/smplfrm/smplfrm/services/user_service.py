"""Users: look them up, check their passwords, and tell who may log in.

Users are the model in the accounts app. Roles are Django groups; the one in
use is the group named ``admin``. Every other part of the code reads users
through this service.
"""

import logging
from typing import Any, Dict, Optional

from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.hashers import UNUSABLE_PASSWORD_PREFIX
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, QuerySet

from smplfrm.jsonapi.exceptions import PasswordInvalidError, UsernameInvalidError
from smplfrm.services.base_service import BaseService
from smplfrm.services.role_service import ADMIN_ROLE, ROLE_NAMES, RoleService

logger = logging.getLogger(__name__)

User = get_user_model()

ADMIN_GROUP = ADMIN_ROLE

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
    def with_roles(users: QuerySet[User]) -> QuerySet[User]:
        """Reads the roles of the users in one extra query, for the serializer.

        Only groups that are roles are read, each with its role row for the
        public id: any other group grants nothing.
        """
        return users.prefetch_related(
            Prefetch(
                "groups",
                queryset=Group.objects.filter(
                    name__in=ROLE_NAMES, role__isnull=False
                ).select_related("role"),
            )
        )

    @staticmethod
    def find_for_update(pk) -> Optional[User]:
        """The user with this database key, locked until the surrounding step
        ends, or None when the user is gone. Call it inside a transaction."""
        return User.objects.select_for_update().filter(pk=pk).first()

    @staticmethod
    def has_admin_role(user: User) -> bool:
        """Whether the user is in the ``admin`` group."""
        return user.groups.filter(name=ADMIN_GROUP).exists()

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

    @staticmethod
    def find_by_username(username: str) -> QuerySet[User]:
        """Every user whose name matches, ignoring capital letters.

        A name stored by other means can have capitals, so a lookup by name
        compares without case. More than one row can match.
        """
        return User.objects.filter(username__iexact=username)

    @staticmethod
    def check_username(username: str) -> str:
        """The lower-cased user name, once it is known to be allowed.

        Raises:
            UsernameInvalidError: it is not an email address, or it is longer
                than the user name column holds
        """
        username = username.lower()
        try:
            if len(username) > MAX_USERNAME_LENGTH:
                raise ValidationError("too long")
            validate_email(username)
        except ValidationError:
            raise UsernameInvalidError() from None
        return username

    @staticmethod
    def check_new_password(password: str, user: Optional[User] = None) -> None:
        """Refuses a password that breaks the rules.

        The rules: 12 to 256 characters, and the validators in the settings
        (not too like the user's name, not common, not only digits). The length
        is looked at first, so a huge value never reaches a validator that
        would spend time on it. One error for every rule: the answer does not
        say which rule a password broke.

        Raises:
            PasswordInvalidError: the password is not allowed
        """
        if len(password) > MAX_PASSWORD_LENGTH:
            raise PasswordInvalidError()
        try:
            validate_password(password, user)
        except ValidationError:
            raise PasswordInvalidError() from None

    @staticmethod
    def passwordless_admins() -> QuerySet[User]:
        """Administrators with no usable password: what a setup that stopped
        after its second step leaves behind."""
        return User.objects.filter(groups__name=ADMIN_GROUP).filter(
            password__startswith=UNUSABLE_PASSWORD_PREFIX
        )

    def create_first_admin(self, username: str, grant) -> User:
        """Makes the first administrator, with no password yet.

        Runs as one step: a failure leaves no user, no role and no change to
        the grant. An administrator left by an earlier setup that stopped
        before a password was set is replaced, so setup can be started again.

        Args:
            username: the email address, as sent
            grant: the setup grant of the caller, which is bound to the new user

        Raises:
            UsernameInvalidError: the name is not allowed, or another user
                already has it
        """
        # Imported here: SetupService reads users through this service too.
        from smplfrm.services.setup_service import SetupService

        username = self.check_username(username)
        try:
            with transaction.atomic():
                # The leftover goes first, so its own address can be used again.
                self.passwordless_admins().delete()
                if User.objects.filter(username__iexact=username).exists():
                    raise UsernameInvalidError(
                        detail="This email address is already in use."
                    )
                user = self.create({"username": username})
                user.groups.add(RoleService().create({"name": ADMIN_GROUP}).group)
                SetupService.bind_user(grant, user)
        except IntegrityError:
            # Another request took the address between the check and the write.
            raise UsernameInvalidError(
                detail="This email address is already in use."
            ) from None
        return user

    @staticmethod
    def set_password(user: User, password: str) -> None:
        """Stores a new password, already checked by the caller."""
        user.set_password(password)
        user.save(update_fields=["password", "updated"])

    def change_password(self, user: User, password: str, keep_session) -> str:
        """Changes a password for a user who is logged in, in one step.

        The new password is stored, every other session of the user ends, and
        the session the change was made from gets a new cookie value, so a copy
        of its old cookie is useless. If any part fails the old password stays.

        Args:
            user: the user whose password changes
            password: the new password, already checked by the caller
            keep_session: the session the caller is using; it stays

        Returns:
            The new cookie value of ``keep_session``.
        """
        # Imported here: SessionService reads users through this service.
        from smplfrm.services.session_service import SessionService

        with transaction.atomic():
            self.set_password(user, password)
            ended = SessionService.end_others(user, keep=keep_session)
            cookie = SessionService().renew_cookie(keep_session)
        logger.info(
            "Password changed: user=%s other_sessions_ended=%d",
            user.external_id,
            ended,
        )
        return cookie

    def reset_password(self, user: User, password: str) -> int:
        """Sets a password from the host, in one step. Returns how many
        sessions of the user ended.

        Every session of the user ends. When the user is an administrator whose
        first-run setup never got a password, the setup code and grants left
        over are removed too, so the state matches a setup that finished.
        """
        # Imported here: both services read users through this service.
        from smplfrm.services.session_service import SessionService
        from smplfrm.services.setup_service import SetupService

        with transaction.atomic():
            # Looked at before the password is set: afterwards the account is
            # no longer a leftover of a setup that stopped half way.
            unfinished_setup = self.passwordless_admins().filter(pk=user.pk).exists()
            self.set_password(user, password)
            ended = SessionService.end_others(user)
            if unfinished_setup:
                SetupService.finish()
        logger.info(
            "Password reset from the host: user=%s sessions_ended=%d",
            user.external_id,
            ended,
        )
        return ended
