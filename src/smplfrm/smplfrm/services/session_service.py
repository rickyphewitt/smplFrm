"""Login sessions: make one, find it again from its cookie, end it.

A session proves a login with a random value in an HttpOnly cookie. The
database keeps only the SHA-256 hash of that value, so a copy of the database
cannot be replayed as a login. Nothing here logs the value or its hash.

A session ends at the first of two times: when it has been unused for
``IDLE_TIMEOUT``, or ``SESSION_LIFETIME`` after login. Using it never moves the
second time, so a stolen cookie that is used every day still stops working.
"""

import hashlib
import logging
import secrets
from datetime import timedelta
from typing import Any, Dict, Optional

from django.db import transaction
from django.db.models import Case, IntegerField, Q, QuerySet, Value, When
from django.utils import timezone

from smplfrm.models import LoginSession
from smplfrm.services.base_service import BaseService
from smplfrm.services.user_service import UserService

logger = logging.getLogger(__name__)

# A session that nobody uses for a week is a forgotten login on a device that
# is gone or shared; a week still spares a daily user any re-login.
IDLE_TIMEOUT = timedelta(days=7)
# Idle time alone lets a cookie that is used every week live for ever. A
# month is long enough that a person logs in about once a month per device,
# and short enough to bound how long a stolen cookie can be used. The cookie
# is given this lifetime once, at login.
SESSION_LIFETIME = timedelta(days=30)
# One user keeps this many live sessions. A script that logs in on every run
# would otherwise fill the list with rows nobody can tell apart; the oldest
# row (least recently used) is dropped to make room for a new login.
MAX_LIVE_SESSIONS = 20
# last_seen, ip and user_agent are written at most this often per session, so
# a page that polls every second costs one write a minute.
WRITE_INTERVAL = timedelta(seconds=60)

MAX_USER_AGENT_LENGTH = 255
# The cookie value is 43 characters; anything much longer is not ours and is
# not hashed.
MAX_COOKIE_LENGTH = 128


def hash_token(token: str) -> str:
    """Hex SHA-256 of a session cookie value."""
    return hashlib.sha256(token.encode()).hexdigest()


def cookie_max_age(session: LoginSession, now=None) -> int:
    """Seconds a cookie for this session should live from now: until it expires."""
    now = now or timezone.now()
    return max(int((session.expires_at - now).total_seconds()), 0)


class SessionService(BaseService):
    """Makes, finds, lists and ends login sessions.

    A session has no soft delete: an ended session is gone, and its row is
    removed. So ``delete`` and ``destroy`` both remove the row.
    """

    @staticmethod
    def live() -> QuerySet[LoginSession]:
        """Sessions that are neither idle for too long nor past their end."""
        now = timezone.now()
        return LoginSession.objects.filter(
            last_seen__gt=now - IDLE_TIMEOUT, expires_at__gt=now
        )

    def create(self, data: Dict[str, Any]) -> LoginSession:
        """Makes a session for a user, which is a login.

        Args:
            data: ``user`` (the account that logged in), ``ip`` and
                ``user_agent`` of the request, and optionally
                ``replacing_token``, the cookie value of a session the same
                browser already holds.

        The returned session carries the new cookie value as ``cookie_value``.
        It is not stored: only its hash is, so this is the one time it exists.

        When ``replacing_token`` names a live session, that session is deleted
        first, so logging in again leaves no stray row. When the user then
        still holds the maximum number of live sessions, the least recently
        used ones are deleted. All of it is one transaction.
        """
        # shortcut: two logins of one user at the same instant can both see
        # room and leave 21 rows. SQLite runs one writer at a time and the
        # next login trims the extra, so no lock is taken; move to a locking
        # read if the database ever changes.
        user = data["user"]
        token = secrets.token_urlsafe(32)
        now = timezone.now()
        with transaction.atomic():
            old = self.find(data.get("replacing_token"))
            if old is not None:
                self.delete(old.external_id)
            live = self.live().filter(user=user)
            surplus = live.count() - (MAX_LIVE_SESSIONS - 1)
            if surplus > 0:
                oldest = live.order_by("last_seen", "pk")[:surplus]
                LoginSession.objects.filter(pk__in=[s.pk for s in oldest]).delete()
            session = LoginSession.objects.create(
                user=user,
                token_hash=hash_token(token),
                last_seen=now,
                expires_at=now + SESSION_LIFETIME,
                ip=(data.get("ip") or "")[:45],
                user_agent=(data.get("user_agent") or "")[:MAX_USER_AGENT_LENGTH],
            )
            # ``created`` is set by the database layer a moment after ``now``;
            # count from it, so a new session reads as never used and ends a
            # whole lifetime after it was made.
            session.last_seen = session.created
            session.expires_at = session.created + SESSION_LIFETIME
            session.save(update_fields=["last_seen", "expires_at"])
        session.cookie_value = token
        return session

    def read(self, ext_id: str, deleted: bool = False) -> LoginSession:
        """The session with this public id (``deleted`` is unused: rows are
        removed, not flagged).

        Raises:
            LoginSession.DoesNotExist: no session matches
        """
        return LoginSession.objects.get(external_id=ext_id)

    def list(self, **kwargs) -> QuerySet[LoginSession]:
        """Live sessions matching ``kwargs``."""
        return self.live().filter(**kwargs)

    def update(self, entity: LoginSession) -> LoginSession:
        entity.save()
        return entity

    def delete(self, ext_id: str) -> None:
        """Ends a session: its row is removed, so its cookie stops working."""
        LoginSession.objects.filter(external_id=ext_id).delete()

    def destroy(self, ext_id: str) -> None:
        """Same as ``delete``: a session is never kept once it has ended."""
        self.delete(ext_id)

    def find(self, token: Optional[str]) -> Optional[LoginSession]:
        """The live session holding this cookie value, or None.

        A session of an account that cannot be used any more is not found.
        """
        if not token or len(token) > MAX_COOKIE_LENGTH:
            return None
        session = (
            self.live()
            .filter(token_hash=hash_token(token))
            .select_related("user")
            .first()
        )
        if session is None or not UserService.can_log_in(session.user):
            return None
        return session

    @staticmethod
    def record_use(session: LoginSession, ip: str, user_agent: str, now=None) -> None:
        """Notes that a request used the session.

        ``last_seen``, ``ip`` and ``user_agent`` are written together, at
        most once a minute.
        """
        now = now or timezone.now()
        if now - session.last_seen >= WRITE_INTERVAL:
            session.last_seen = now
            session.ip = (ip or "")[:45]
            session.user_agent = (user_agent or "")[:MAX_USER_AGENT_LENGTH]
            session.save(update_fields=["last_seen", "ip", "user_agent", "updated"])

    @staticmethod
    def end_others(user, keep: Optional[LoginSession] = None) -> int:
        """Ends every session of the user except ``keep``. Returns how many.

        With no ``keep`` every session of the user ends.
        """
        sessions = LoginSession.objects.filter(user=user)
        if keep is not None:
            sessions = sessions.exclude(pk=keep.pk)
        deleted, _ = sessions.delete()
        return deleted

    @staticmethod
    def renew_cookie(session: LoginSession) -> str:
        """Gives the session a new cookie value and returns it.

        The public id and the end time stay as they are. The old value stops
        working at once, so a copy of the old cookie is useless.
        """
        token = secrets.token_urlsafe(32)
        session.token_hash = hash_token(token)
        session.save(update_fields=["token_hash", "updated"])
        return token

    def list_for(self, user, own: LoginSession) -> QuerySet:
        """The user's live sessions: their own first, then newest use first."""
        own_first = Case(
            When(pk=own.pk, then=Value(0)),
            default=Value(1),
            output_field=IntegerField(),
        )
        return (
            self.live()
            .filter(user=user)
            .select_related("user")
            .annotate(_own_first=own_first)
            .order_by("_own_first", "-last_seen", "external_id")
        )

    def clear_expired(self) -> int:
        """Deletes sessions that are idle for too long or past their end.
        Returns how many were deleted."""
        now = timezone.now()
        deleted, _ = LoginSession.objects.filter(
            Q(last_seen__lte=now - IDLE_TIMEOUT) | Q(expires_at__lte=now)
        ).delete()
        return deleted
