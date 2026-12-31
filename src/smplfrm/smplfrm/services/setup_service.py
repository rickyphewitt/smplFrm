"""First-run setup: the setup code, its lock, and the setup grant.

Setup proves that the person at the screen controls the host. The server
prints a short random code in its log. Sending that code to the setup route
trades it for a grant, a cookie that lets the same browser create the first
account and set its password. A grant is not a login.

Everything is kept in the database. The web server runs several worker
processes, and a grant or the count of wrong codes must be the same in all of
them. Only hashes of the code and of the grant's cookie value are stored, and
nothing here logs either value.
"""

import hashlib
import hmac
import logging
import math
import secrets
from datetime import timedelta
from typing import Any, Dict, Optional

from django.db import transaction
from django.db.models import F, Max, QuerySet
from django.utils import timezone

from smplfrm.models import SetupCode, SetupFailure, SetupGrant
from smplfrm.services.base_service import BaseService
from smplfrm.services.exceptions import ServiceError
from smplfrm.services.frame_service import FrameService
from smplfrm.services.user_service import UserService

logger = logging.getLogger(__name__)

# No 0, O, 1 or I: the code is read from a log and typed by hand.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
# The cookie is given this lifetime once. Using it never makes it longer.
GRANT_LIFETIME = timedelta(minutes=30)
# Steps 2 and 3 need a handful of calls, even with a mistake or two. Ten is
# room for that and stops a stolen grant from being used to try many values.
GRANT_MAX_CALLS = 10
# Five wrong codes in fifteen minutes lock setup for fifteen minutes, counted
# from the fifth. One lock covers the whole route.
LOCK_AFTER_FAILURES = 5
LOCK_WINDOW = timedelta(minutes=15)
LOCK_LENGTH = timedelta(minutes=15)


class SetupGrantStale(ServiceError):
    """The grant no longer has an account: another setup replaced it."""

    code = "forbidden"
    detail = "Access denied"


def hash_secret(value: str) -> str:
    """Hex SHA-256 of a code or of a cookie value."""
    return hashlib.sha256(value.encode()).hexdigest()


def normalize_code(code: str) -> str:
    """The code as stored: upper case, with no spaces or dashes."""
    return "".join(code.replace("-", "").split()).upper()


def seconds_until(moment, now=None) -> int:
    """Whole seconds from now to ``moment``, rounded up, never below zero."""
    now = now or timezone.now()
    return max(math.ceil((moment - now).total_seconds()), 0)


class SetupService(BaseService):
    """Makes the setup code, locks wrong guesses, and holds the setup grants.

    As a service of entities it manages grants: ``create`` makes one.
    """

    def create(self, data: Dict[str, Any]) -> SetupGrant:
        """Makes a grant, for a person who sent the right code.

        Returns the grant carrying the new cookie value as ``cookie_value``.
        It is not stored: only its hash is, so this is the one time it exists.
        Expired grants are removed on the way, so the table does not grow.
        """
        token = secrets.token_urlsafe(32)
        now = timezone.now()
        SetupGrant.objects.filter(expires_at__lte=now).delete()
        grant = SetupGrant.objects.create(
            token_hash=hash_secret(token), expires_at=now + GRANT_LIFETIME
        )
        grant.cookie_value = token
        return grant

    def read(self, ext_id: str, deleted: bool = False) -> SetupGrant:
        """The grant with this public id (``deleted`` is unused: rows are
        removed, not flagged).

        Raises:
            SetupGrant.DoesNotExist: no grant matches
        """
        return SetupGrant.objects.get(external_id=ext_id)

    def list(self, **kwargs) -> QuerySet[SetupGrant]:
        """Grants that have not run out, matching ``kwargs``."""
        return SetupGrant.objects.filter(expires_at__gt=timezone.now(), **kwargs)

    def update(self, entity: SetupGrant) -> SetupGrant:
        entity.save()
        return entity

    def delete(self, ext_id: str) -> None:
        """Ends a grant: its row is removed, so its cookie stops working."""
        SetupGrant.objects.filter(external_id=ext_id).delete()

    def destroy(self, ext_id: str) -> None:
        """Same as ``delete``: a grant is never kept once it has ended."""
        self.delete(ext_id)

    def make_code(self) -> str:
        """Makes a new setup code and returns it.

        The old code stops working and the wrong guesses counted so far are
        forgotten, so a lock ends when the server starts again. Whoever can
        start it can already read the new code in its log, so this gives a
        guesser nothing, and it means a stranger who keeps the lock on cannot
        keep the owner out. This is the one time the code exists in plain text.
        """
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        with transaction.atomic():
            SetupCode.objects.all().delete()
            SetupFailure.objects.all().delete()
            SetupCode.objects.create(code_hash=hash_secret(code))
        return code

    def lock_seconds_left(self, now=None) -> int:
        """Seconds until setup accepts a code again; 0 when it is not locked."""
        now = now or timezone.now()
        ends = SetupFailure.objects.filter(locked_until__gt=now).aggregate(
            end=Max("locked_until")
        )["end"]
        return seconds_until(ends, now) if ends else 0

    def redeem(self, code: str) -> Optional[SetupGrant]:
        """Trades a code for a grant, or counts a wrong code and returns None.

        The caller checks the lock first. A right code is not single use: the
        same code makes a new grant each time, until setup finishes or the
        server starts again and makes a new code.
        """
        wanted = SetupCode.objects.values_list("code_hash", flat=True).first()
        given = hash_secret(normalize_code(code))
        # A compare that takes the same time however many characters match.
        if wanted is not None and hmac.compare_digest(wanted, given):
            return self.create({})
        self._record_failure()
        return None

    def _record_failure(self, now=None) -> None:
        """Adds a wrong code. The one that fills the allowance starts the lock."""
        now = now or timezone.now()
        SetupFailure.objects.filter(created__lte=now - 2 * LOCK_WINDOW).delete()
        failure = SetupFailure.objects.create()
        recent = SetupFailure.objects.filter(created__gt=now - LOCK_WINDOW).count()
        if recent >= LOCK_AFTER_FAILURES:
            failure.locked_until = now + LOCK_LENGTH
            failure.save(update_fields=["locked_until", "updated"])
            # There is no account in setup, so no user to name.
            logger.info(
                "Setup code lock started: user=unknown wrong_codes=%d "
                "locked_for_minutes=%d",
                recent,
                LOCK_LENGTH.total_seconds() // 60,
            )

    @staticmethod
    def bind_user(grant: SetupGrant, user) -> None:
        """Ties a grant to the account it made, so only that account's
        password can be set with it."""
        grant.user = user
        grant.save(update_fields=["user", "updated"])

    def complete(self, grant: SetupGrant, password: str, frame=None):
        """Finishes setup: sets the first password and closes setup.

        One step: the password is stored, the setup code and every grant are
        removed, and the frame of the browser that did setup, if it is waiting
        for approval, becomes active. Without that the browser would land on a
        pairing card with nobody able to approve it. A blocked frame stays
        blocked. A failure leaves setup open.

        Args:
            grant: the caller's grant
            password: the new password, as sent and already trimmed
            frame: the frame named by the caller's frame cookie, or None

        Returns:
            The user whose password was set.

        Raises:
            PasswordInvalidError: the password breaks the rules
            SetupGrantStale: the account of the grant is gone
        """
        UserService.check_new_password(password, grant.user)
        with transaction.atomic():
            # Read again inside the step: the account may have been replaced by
            # another browser's setup since the grant was checked.
            user = UserService.find_for_update(grant.user_id)
            if user is None:
                raise SetupGrantStale()
            UserService.set_password(user, password)
            self.finish()
            if frame is not None:
                FrameService().approve(frame)
        logger.info("Setup finished: user=%s", user.external_id)
        return user

    @staticmethod
    def find_grant(token: Optional[str]) -> Optional[SetupGrant]:
        """The grant that has not run out and holds this cookie value, or None."""
        if not token or len(token) > 128:
            return None
        return (
            SetupGrant.objects.filter(
                token_hash=hash_secret(token), expires_at__gt=timezone.now()
            )
            .select_related("user")
            .first()
        )

    @staticmethod
    def count_call(grant: SetupGrant) -> bool:
        """Counts one call on a grant. False when the grant has no calls left.

        One statement does the check and the count, so two requests at the
        same moment cannot both take the last call.
        """
        return bool(
            SetupGrant.objects.filter(pk=grant.pk, calls__lt=GRANT_MAX_CALLS).update(
                calls=F("calls") + 1
            )
        )

    @staticmethod
    def finish() -> bool:
        """Closes setup: no grant and no code is left.

        Returns whether anything was there. The host command that sets a
        password uses the answer to tell whether it cleaned up an unfinished
        setup.
        """
        grants, _ = SetupGrant.objects.all().delete()
        codes, _ = SetupCode.objects.all().delete()
        return bool(grants or codes)
