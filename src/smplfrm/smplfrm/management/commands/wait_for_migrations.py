"""Wait until the database answers and every migration is applied (#323).

The worker and beat roles in docker/images/entrypoint.sh run this before
Celery. Only the web role migrates, and in the split compose all three start
together, so worker and beat wait here instead of reading half-built tables.
"""

import time

from django.core.management.base import BaseCommand, CommandError

from smplfrm.services.health_service import migrations_applied

# Seconds between checks. A check opens the database and reads the
# migration table, which takes milliseconds.
DEFAULT_INTERVAL = 2

# 300 s: a fresh install migrates in about 15 s here, and an upgrade with a
# data migration on a Raspberry Pi can take minutes. Past this the web role
# has most likely failed. Exiting non-zero lets `restart: unless-stopped`
# start the wait again, and the log says why.
DEFAULT_TIMEOUT = 300

# Seconds between "Waiting" lines, so a long wait does not flood the log.
LOG_INTERVAL = 10


class Command(BaseCommand):
    help = "Wait for the database and for all migrations to be applied."

    def add_arguments(self, parser):
        parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
        parser.add_argument("--interval", type=float, default=DEFAULT_INTERVAL)

    def handle(self, *args, timeout, interval, **options):
        start = time.monotonic()
        last_log = None
        while True:
            if migrations_applied():
                self.stdout.write("Database ready and migrations applied.")
                return
            now = time.monotonic()
            elapsed = now - start
            if elapsed >= timeout:
                raise CommandError(
                    f"Migrations not applied after {timeout:g} s. Check the "
                    "web service logs; it applies them."
                )
            if last_log is None or now - last_log >= LOG_INTERVAL:
                self.stdout.write(
                    f"Waiting for the web service to apply migrations "
                    f"({elapsed:.0f} s of {timeout:g} s)."
                )
                last_log = now
            time.sleep(min(interval, timeout - elapsed))
