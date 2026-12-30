"""Sets a new password for a user, from the host.

Usage: python manage.py reset_password <username>

This is the way back in when the password is lost: nobody can do it through the
web, because the web route needs the current password. Whoever can run it
already controls the host and the database.

In one step it sets the password and ends every session of that user, so the
user is logged out everywhere. It then lifts any lock on the name left by wrong
passwords. When the user is an administrator whose first-run setup never got a
password, it also removes the leftover setup code and grants, so the state is
the same as after a normal setup.

The password is asked for twice without echo and is never taken from the
command line.
"""

from getpass import getpass

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from smplfrm import login_lock
from smplfrm.jsonapi.exceptions import PasswordInvalidError
from smplfrm.services.session_service import SessionService
from smplfrm.services.setup_service import SetupService
from smplfrm.services.user_service import UserService


class Command(BaseCommand):
    help = "Set a new password for a user and end all of that user's sessions."

    def add_arguments(self, parser):
        parser.add_argument("username", help="The user name, an email address.")

    def handle(self, *args, **options):
        matches = list(UserService.find_by_username(options["username"])[:2])
        if not matches:
            raise CommandError("No user with that username.")
        if len(matches) > 1:
            raise CommandError("More than one user matches that username.")
        user = matches[0]

        # Spaces around a password are dropped everywhere in the API.
        first = getpass("New password: ").strip()
        second = getpass("New password (again): ").strip()
        if first != second:
            raise CommandError("The two passwords do not match.")
        try:
            UserService.check_new_password(first, user)
        except PasswordInvalidError as e:
            raise CommandError(str(e.detail)) from None

        with transaction.atomic():
            # Looked at before the password is set: afterwards the account is
            # no longer a leftover of a setup that stopped half way.
            unfinished_setup = UserService.passwordless_admins().filter(pk=user.pk)
            was_unfinished = unfinished_setup.exists()
            UserService.set_password(user, first)
            SessionService.end_others(user)
            if was_unfinished:
                SetupService.finish()

        try:
            login_lock.clear_lock(user.username)
        except Exception:
            # The password is changed, so this is not a failure. The lock ends
            # by itself.
            self.stderr.write(
                "Warning: the login lock could not be cleared because the cache "
                "cannot be reached. It ends by itself within 15 minutes."
            )
        self.stdout.write(f"The password of {user.username} was changed.")
