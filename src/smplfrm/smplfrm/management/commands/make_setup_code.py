"""Makes the first-run setup code and prints it once.

The start script runs this after the database is migrated and before the web
server starts, so the code is made once per start. It does nothing once an
administrator who can log in exists. Only a hash of the code is stored, so the
printed line is the one place the code can be read.
"""

from django.core.management.base import BaseCommand

from smplfrm.services.setup_service import SetupService
from smplfrm.services.user_service import UserService


class Command(BaseCommand):
    help = (
        "Make the setup code for the first account and print it. Does nothing "
        "once setup is done."
    )

    def handle(self, *args, **options):
        if UserService.admin_exists():
            self.stdout.write("Setup is already done, so no setup code was made.")
            return
        code = SetupService().make_code()
        self.stdout.write(
            f"Setup code: {code}\n"
            "Use it to create the first account. It works until setup is "
            "finished or the server starts again."
        )
