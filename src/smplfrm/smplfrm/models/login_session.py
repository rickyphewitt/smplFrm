from django.conf import settings
from django.db import models

from smplfrm.models.base import ModelBase, generate_external_id


class LoginSession(ModelBase):
    """One login of one user on one browser or script.

    The browser proves it holds the session with a random value in an
    HttpOnly cookie. Only the SHA-256 hash of that value is stored here, so a
    copy of the database cannot be replayed as a login. ``external_id`` is the
    public id shown in the sessions list; it is a different random value from
    the cookie, so listing a session never shows a credential.

    A session ends when it has been idle too long, when it reaches
    ``expires_at``, or when it is deleted (logout, revoke). Ended sessions are hard
    deleted, so the ``deleted`` column from ``ModelBase`` is never set.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="login_sessions",
    )
    # A session is found by its public id, so it must be unique, which the
    # shared base does not enforce.
    external_id = models.CharField(
        max_length=16, unique=True, default=generate_external_id
    )
    # Hex SHA-256 of the cookie value. Never serialized or logged.
    token_hash = models.CharField(max_length=64, unique=True)
    # Last request that used the session; written at most once a minute.
    last_seen = models.DateTimeField()
    # The session ends here whatever its use. Set at login, never moved. The
    # cookie lives until this time too.
    expires_at = models.DateTimeField()
    # The direct peer address and User-Agent of the latest request that wrote
    # last_seen. Proxy headers are not trusted.
    ip = models.CharField(max_length=45, blank=True, default="")
    user_agent = models.CharField(max_length=255, blank=True, default="")

    class JSONAPIMeta:
        # The resource type this model is shown as.
        resource_name = "sessions"

    class Meta:
        db_table = "login_session"
