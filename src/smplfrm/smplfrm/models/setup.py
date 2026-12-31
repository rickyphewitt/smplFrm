from django.conf import settings
from django.db import models

from smplfrm.models.base import ModelBase, generate_external_id


class SetupCode(ModelBase):
    """The code that proves a person can read the server's log.

    At most one row exists. Only the SHA-256 hash of the code is stored, in
    the database and not in a process, so every web worker accepts the same
    code even though only one process printed it. The row is deleted when
    first-run setup finishes.
    """

    code_hash = models.CharField(max_length=64)

    class Meta:
        db_table = "setup_code"


class SetupFailure(ModelBase):
    """One wrong setup code, kept so every worker sees the same lock.

    The lock is counted from these rows and not from the cache, so a cache
    flush does not end it. Making a new setup code, which happens each time the
    server starts, deletes them. The failure that fills the allowance carries
    the time the lock ends.
    """

    locked_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "setup_failure"


class SetupGrant(ModelBase):
    """Permission to run steps 2 and 3 of first-run setup, held in a cookie.

    A grant is not a login: it opens only the two setup writes and ends when
    setup finishes or its time is up. Only the SHA-256 hash of the cookie
    value is stored. ``external_id`` is the public id of the grant, a
    different random value from the cookie.
    """

    external_id = models.CharField(
        max_length=16, unique=True, default=generate_external_id
    )
    # Hex SHA-256 of the cookie value. Never serialized or logged.
    token_hash = models.CharField(max_length=64, unique=True)
    # Set by step 2. Becomes empty when that user is deleted or replaced by a
    # later run, which makes this grant useless.
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="setup_grants",
    )
    expires_at = models.DateTimeField()
    # Calls to the two setup writes, counted whether they succeed or not.
    calls = models.PositiveSmallIntegerField(default=0)

    class JSONAPIMeta:
        # The resource type this model is shown as.
        resource_name = "setups"

    class Meta:
        db_table = "setup_grant"
