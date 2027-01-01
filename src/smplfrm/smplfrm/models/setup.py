from django.conf import settings
from django.db import models

from smplfrm.models.base import ModelBase, generate_external_id


class SetupCode(ModelBase):
    """First-run setup: the code, the count of wrong codes, and the account
    being made.

    At most one row exists, and a new one is made at each start of the server,
    so everything about a setup that is under way (the lock, the call count,
    the half-made account) goes with it. The row is deleted when setup
    finishes, which also ends every setup cookie, because a cookie names the
    row by ``external_id``.

    Only the SHA-256 hash of the code is stored. It is in the database and not
    in a process, so every web worker accepts the same code, even though only
    one process printed it.
    """

    # Named by the setup cookie, so it must be unique, which the shared base
    # does not enforce.
    external_id = models.CharField(
        max_length=16, unique=True, default=generate_external_id
    )
    code_hash = models.CharField(max_length=64)
    # Wrong codes since ``window_started``. They are raised by one SQL
    # statement, so several web workers agree on the count.
    failed_count = models.PositiveSmallIntegerField(default=0)
    window_started = models.DateTimeField(null=True, blank=True)
    # While this is in the future, setup refuses every code, the right one
    # included.
    locked_until = models.DateTimeField(null=True, blank=True)
    # The account made by step 2, which step 3 gives its password. Empty again
    # if that account is deleted or replaced.
    pending_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    # Calls to the two setup writes, counted whether they succeed or not.
    # Entering the right setup code again sets it back to 0.
    calls = models.PositiveSmallIntegerField(default=0)

    class JSONAPIMeta:
        # The resource type this model is shown as.
        resource_name = "setups"

    class Meta:
        db_table = "setup_code"
