"""First-run setup: the setup code, its lock, and the setup cookie.

Setup proves that the person at the screen controls the host. The server
prints a short random code in its log. Sending that code to the setup route
sets a signed cookie that lets the same browser create the first account and
set its password. The cookie is not a login.

One row, ``SetupCode``, holds everything about a setup that is under way: the
hash of the code, the count of wrong codes and the lock, the account made by
step 2 and the number of calls used. It is in the database, not in a process,
because the web server runs several worker processes that must agree. A new
row is made at each start, so all of it starts over then. The row is deleted
when setup finishes. The cookie holds only the row's public id, signed with
Django's signer, so nothing about the cookie is stored, and deleting the row
ends every cookie. Only a hash of the code is stored, and nothing here logs it.
"""

import hashlib
import hmac
import logging
import math
import secrets
from datetime import timedelta
from typing import Any, Dict, Optional

from django.core import signing
from django.db import transaction
from django.db.models import F, Q, QuerySet
from django.utils import timezone

from smplfrm.models import SetupCode
from smplfrm.services.base_service import BaseService
from smplfrm.services.exceptions import ServiceError
from smplfrm.services.frame_service import FrameService
from smplfrm.services.user_service import UserService

logger = logging.getLogger(__name__)

# No 0, O, 1 or I: the code is read from a log and typed by hand.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
# The cookie is signed with its time and is refused after this long. Using it
# never makes it longer: only sending the code again makes a new cookie.
COOKIE_LIFETIME = timedelta(minutes=30)
COOKIE_SALT = "smplfrm.setup"
# Steps 2 and 3 need a handful of calls, even with a mistake or two. Ten is
# room for that and stops a stolen cookie from being used for many tries. The
# count is for the whole setup, not for each cookie, so a new cookie does not
# bring more calls. Entering the right setup code again starts the count over,
# so a person who used the calls up gets back in with the code from the log;
# someone who has only a cookie cannot.
SETUP_MAX_CALLS = 10
# Five wrong codes within fifteen minutes of the first one lock setup for
# fifteen minutes, counted from the fifth. One lock covers the whole route.
LOCK_AFTER_FAILURES = 5
LOCK_WINDOW = timedelta(minutes=15)
LOCK_LENGTH = timedelta(minutes=15)
# A cookie value is a public id, a time and a signature; anything much longer
# is not ours and is not looked at.
MAX_COOKIE_LENGTH = 200


class SetupStale(ServiceError):
    """The account of this setup is gone: another browser's setup replaced it
    or finished first."""

    code = "forbidden"
    detail = "Access denied"


def hash_secret(value: str) -> str:
    """Hex SHA-256 of a setup code."""
    return hashlib.sha256(value.encode()).hexdigest()


def normalize_code(code: str) -> str:
    """The code as stored: upper case, with no spaces or dashes."""
    return "".join(code.replace("-", "").split()).upper()


def seconds_until(moment, now=None) -> int:
    """Whole seconds from now to ``moment``, rounded up, never below zero."""
    now = now or timezone.now()
    return max(math.ceil((moment - now).total_seconds()), 0)


def _signer() -> signing.TimestampSigner:
    return signing.TimestampSigner(salt=COOKIE_SALT)


class SetupService(BaseService):
    """Makes the setup code, locks wrong guesses, and signs the setup cookie.

    As a service of entities it manages the setup row: ``create`` makes a new
    one with a new code.
    """

    def create(self, data: Dict[str, Any]) -> SetupCode:
        """Makes a new setup row with a new code, replacing any old one.

        The old code, its lock, its half-made account and every cookie for it
        stop counting. Whoever can start the server can already read the new
        code in its log, so clearing a lock this way gives a guesser nothing,
        and it means a stranger who keeps the lock on cannot keep the owner
        out.

        The returned row carries the code as ``plain_code``. It is not stored:
        only its hash is, so this is the one time the code exists in plain text.
        """
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        with transaction.atomic():
            SetupCode.objects.all().delete()
            setup = SetupCode.objects.create(code_hash=hash_secret(code))
        setup.plain_code = code
        return setup

    def make_code(self) -> str:
        """Makes a new setup code and returns it."""
        return self.create({}).plain_code

    def read(self, ext_id: str, deleted: bool = False) -> SetupCode:
        """The setup row with this public id (``deleted`` is unused: rows are
        removed, not flagged).

        Raises:
            SetupCode.DoesNotExist: no row matches
        """
        return SetupCode.objects.get(external_id=ext_id)

    def list(self, **kwargs) -> QuerySet[SetupCode]:
        """The setup row, matching ``kwargs``: none or one."""
        return SetupCode.objects.filter(**kwargs)

    def update(self, entity: SetupCode) -> SetupCode:
        entity.save()
        return entity

    def delete(self, ext_id: str) -> None:
        """Ends a setup: its row is removed, so its cookies stop working."""
        SetupCode.objects.filter(external_id=ext_id).delete()

    def destroy(self, ext_id: str) -> None:
        """Same as ``delete``: a setup is never kept once it has ended."""
        self.delete(ext_id)

    @staticmethod
    def sign_cookie(setup: SetupCode) -> str:
        """The value of the setup cookie for this setup: its public id, signed
        with the time. Nothing is stored."""
        return _signer().sign(setup.external_id)

    def lock_seconds_left(self, now=None) -> int:
        """Seconds until setup accepts a code again; 0 when it is not locked."""
        now = now or timezone.now()
        ends = SetupCode.objects.values_list("locked_until", flat=True).first()
        return seconds_until(ends, now) if ends and ends > now else 0

    def redeem(self, code: str) -> Optional[SetupCode]:
        """The setup row when the code is right, or None after counting a wrong
        code.

        The caller checks the lock first. A right code is not single use: it
        works again for each new cookie, until setup finishes or the server
        starts again and makes a new code. A right code also starts the count
        of calls over. It leaves the count of wrong codes alone, so the lock
        cannot be dodged by mixing in a right code.
        """
        setup = SetupCode.objects.first()
        given = hash_secret(normalize_code(code))
        # A compare that takes the same time however many characters match.
        if setup is not None and hmac.compare_digest(setup.code_hash, given):
            SetupCode.objects.filter(pk=setup.pk).update(calls=0)
            setup.calls = 0
            return setup
        self._record_failure()
        return None

    def _record_failure(self, now=None) -> None:
        """Counts a wrong code. The fifth within the window starts the lock.

        Each step is one SQL statement, so several web workers counting at the
        same moment agree and no wrong code is lost.
        """
        now = now or timezone.now()
        setup = SetupCode.objects.first()
        if setup is None:
            return
        row = SetupCode.objects.filter(pk=setup.pk)
        # The window of the earlier wrong codes ran out: count again from none.
        row.filter(window_started__lte=now - LOCK_WINDOW).update(
            failed_count=0, window_started=None
        )
        # The window runs from the first wrong code.
        row.filter(window_started__isnull=True).update(window_started=now)
        row.update(failed_count=F("failed_count") + 1)
        started = row.filter(
            Q(locked_until__isnull=True) | Q(locked_until__lte=now),
            failed_count__gte=LOCK_AFTER_FAILURES,
        ).update(locked_until=now + LOCK_LENGTH)
        if started:
            # There is no account in setup, so no user to name.
            logger.info(
                "Setup code lock started: user=unknown wrong_codes=%d "
                "locked_for_minutes=%d",
                LOCK_AFTER_FAILURES,
                LOCK_LENGTH.total_seconds() // 60,
            )

    @staticmethod
    def bind_user(setup: SetupCode, user) -> None:
        """Ties the setup to the account step 2 made, so only that account's
        password can be set, and an earlier half-made account is forgotten."""
        setup.pending_user = user
        setup.save(update_fields=["pending_user", "updated"])

    def complete(self, setup: SetupCode, password: str, frame=None):
        """Finishes setup: sets the first password and closes setup.

        One step: the password is stored, the setup row is removed (which ends
        every cookie), and the frame of the browser that did setup, if it is
        waiting for approval, becomes active. Without that the browser would
        land on a pairing card with nobody able to approve it. A blocked frame
        stays blocked. A failure leaves setup open. Of two browsers that set
        up at once, the first to get here wins and the other is refused.

        Args:
            setup: the caller's setup row
            password: the new password, as sent and already trimmed
            frame: the frame named by the caller's frame cookie, or None

        Returns:
            The user whose password was set.

        Raises:
            PasswordInvalidError: the password breaks the rules
            SetupStale: the account of this setup is gone
        """
        UserService.check_new_password(password, setup.pending_user)
        with transaction.atomic():
            # Read again inside the step: the account may have been replaced,
            # or setup finished, since the cookie was checked.
            current = SetupCode.objects.select_for_update().filter(pk=setup.pk).first()
            if current is None or current.pending_user_id is None:
                raise SetupStale()
            user = UserService.find_for_update(current.pending_user_id)
            if user is None:
                raise SetupStale()
            UserService.set_password(user, password)
            self.finish()
            if frame is not None:
                FrameService().approve(frame)
        logger.info("Setup finished: user=%s", user.external_id)
        return user

    @staticmethod
    def signed_setup_id(cookie_value: Optional[str]) -> Optional[str]:
        """The setup id in a cookie value that this server signed and that is
        not older than its lifetime, or None.

        It says nothing about whether that setup still exists: a cookie of a
        setup that finished, or was replaced by a start, still has a good
        signature.
        """
        if not cookie_value or len(cookie_value) > MAX_COOKIE_LENGTH:
            return None
        try:
            return _signer().unsign(
                cookie_value, max_age=COOKIE_LIFETIME.total_seconds()
            )
        except signing.BadSignature:
            return None

    @classmethod
    def find_setup(cls, cookie_value: Optional[str]) -> Optional[SetupCode]:
        """The setup row a cookie value names, or None.

        A value that is missing, not signed by this server, altered, older than
        its lifetime, or for a setup that has ended counts as no cookie.
        """
        ext_id = cls.signed_setup_id(cookie_value)
        if ext_id is None:
            return None
        return SetupCode.objects.filter(external_id=ext_id).first()

    @staticmethod
    def count_call(setup: SetupCode) -> bool:
        """Counts one call of the setup. False when it has no calls left.

        One statement does the check and the count, so two requests at the
        same moment cannot both take the last call.
        """
        return bool(
            SetupCode.objects.filter(pk=setup.pk, calls__lt=SETUP_MAX_CALLS).update(
                calls=F("calls") + 1
            )
        )

    @staticmethod
    def finish() -> bool:
        """Closes setup: no setup row is left, so no cookie works.

        Returns whether anything was there. The host command that sets a
        password uses the answer to tell whether it cleaned up an unfinished
        setup.
        """
        deleted, _ = SetupCode.objects.all().delete()
        return bool(deleted)
