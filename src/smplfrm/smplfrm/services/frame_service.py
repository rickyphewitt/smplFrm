"""Frames: register a display, find it again from its cookie, track its status.

A frame proves who it is with a random credential in an HttpOnly cookie.
The database keeps only the SHA-256 hash of that credential, so a copy of
the database cannot be replayed as a frame. Nothing here logs the
credential or its hash.

Status from the ``X-Smplfrm-Display`` header is stored on the frame's own
``FrameStatus`` row. Writes are kept rare: last-seen at most once a minute,
and status fields only when one of them changed. The shared cache remembers
what was last written so most requests write nothing.
"""

import hashlib
import logging
import secrets
from datetime import timedelta
from typing import Optional

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import (
    Case,
    IntegerField,
    OuterRef,
    Prefetch,
    QuerySet,
    Subquery,
    Value,
    When,
)
from django.utils import timezone

from smplfrm.models import Frame, FrameState, FrameStatus
from smplfrm.services.base_service import BaseService
from smplfrm.services.display_status_header import parse_display_status
from smplfrm.services.exceptions import NameTaken
from smplfrm.services.frame_device_type import (
    browser_name,
    device_type_from_user_agent,
)

logger = logging.getLogger(__name__)

COOKIE_NAME = "smplfrm_frame"
# Ten years: a frame should stay registered until the owner removes it.
COOKIE_MAX_AGE_SECONDS = 10 * 365 * 24 * 60 * 60

# Header key -> FrameStatus column. Kept for every frame.
GENERAL_FIELDS = {
    "fullscreen": "fullscreen",
    "standalone": "display_mode",
    "visibility": "visibility",
}
# Kept only for frames with keep_awake on; dropped for the others.
KEEP_AWAKE_FIELDS = {
    key: key
    for key in (
        "wake_lock_api",
        "lock",
        "video",
        "video_time",
        "video_muted",
        "video_loop",
        "video_visible",
        "video_pip",
    )
}
STATUS_COLUMNS = (*GENERAL_FIELDS.values(), *KEEP_AWAKE_FIELDS.values())

# Last-seen is written at most this often per frame, so a frame polling
# every second costs one write a minute.
LAST_SEEN_INTERVAL = timedelta(seconds=60)
# A frame is stale once unseen for 3 photo refreshes, but never sooner than
# this: last-seen itself can lag by up to a minute.
STALE_FLOOR_SECONDS = 120
STALE_REFRESHES = 3

HEALTH_OK = "ok"
HEALTH_STALE = "stale"
HEALTH_ASLEEP = "asleep"

MAX_USER_AGENT_LENGTH = 512

# (keep_awake, touch_enabled) a new frame starts with, by device type.
# Desktop is on/on because iPad Safari sends a Mac User-Agent and reads as
# desktop, and an iPad frame needs both. A TV has no touch screen. The owner
# can change both flags per frame; frames registered earlier keep theirs.
# The settings window keeps a copy of this table (FRAME_FLAG_DEFAULTS in
# static/main.js) to fill in the edit form: change the two together. A test
# compares them.
FLAG_DEFAULTS = {
    Frame.DEVICE_PHONE: (True, True),
    Frame.DEVICE_TABLET: (True, True),
    Frame.DEVICE_DESKTOP: (True, True),
    Frame.DEVICE_TV: (True, False),
    Frame.DEVICE_UNKNOWN: (True, True),
}

_FRAME_CACHE_PREFIX = "frame:"
# Short, so a frame changed by hand in the database is picked up soon.
_FRAME_CACHE_SECONDS = 300
_STATUS_CACHE_PREFIX = "frame_status:"
_STATUS_CACHE_SECONDS = 24 * 60 * 60
# Default names end in a random suffix so two tablets differ. Six letters
# from 32 give about a billion names per device type and browser, so the
# retries below almost never run, even with many frames from one browser.
_NAME_SUFFIX_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_NAME_SUFFIX_LENGTH = 6
_NAME_ATTEMPTS = 5


def hash_credential(credential: str) -> str:
    """Hex SHA-256 of a frame credential."""
    return hashlib.sha256(credential.encode()).hexdigest()


def _name_suffix() -> str:
    return "".join(
        secrets.choice(_NAME_SUFFIX_ALPHABET) for _ in range(_NAME_SUFFIX_LENGTH)
    )


def _with_current_state(queryset: QuerySet, frame_ref: str) -> QuerySet:
    """Adds ``_current_state_value``: the state of the frame's newest live
    state row. ``frame_ref`` names the frame's primary key in ``queryset``."""
    newest = FrameState.objects.filter(frame=OuterRef(frame_ref)).newest_first()
    return queryset.annotate(_current_state_value=Subquery(newest.values("state")[:1]))


def _ordered(queryset: QuerySet, prefix: str = "") -> QuerySet:
    """Pending frames first, then by name. Needs ``_with_current_state``."""
    return queryset.annotate(
        _pending_last=Case(
            When(_current_state_value=FrameState.STATE_PENDING, then=Value(0)),
            default=Value(1),
            output_field=IntegerField(),
        )
    ).order_by("_pending_last", f"{prefix}name", f"{prefix}external_id")


class FrameNameTaken(NameTaken):
    code = "frame_name_taken"
    detail = "Another frame already uses this name"


class FrameService(BaseService):
    """Register frames, look them up by credential, and track their status.

    A frame is created only by ``register``, which also hands back the
    credential for the cookie, so ``create`` is not supported.
    """

    def create(self, data: dict) -> Frame:
        raise NotImplementedError(
            "Frames are created by register(), which returns the credential"
        )

    def read(self, ext_id: str, deleted: bool = False) -> Frame:
        """The frame with this external id.

        Raises:
            Frame.DoesNotExist: no frame matches
        """
        return Frame.objects.get(external_id=ext_id, deleted=deleted)

    def list(self, **kwargs) -> QuerySet[Frame]:
        """Live frames matching ``kwargs``, by name."""
        return Frame.objects.filter(deleted=False, **kwargs).order_by("name", "pk")

    def update(self, entity: Frame) -> Frame:
        """Save a frame as it is and drop its cached copy.

        Raises:
            FrameNameTaken: another live frame has this name
        """
        try:
            with transaction.atomic():
                entity.save()
        except IntegrityError as e:
            # A concurrent request took the name after the check. Any other
            # constraint (a group deleted meanwhile) is not a name problem.
            # The message is SQLite's, the only database smplFrm supports.
            if "uniq_frame_name" in str(e) or "frame.name" in str(e):
                raise FrameNameTaken()
            raise
        self.forget(entity)
        return entity

    def delete(self, ext_id: str) -> None:
        """Soft-delete a frame: its credential stops working at once."""
        frame = Frame.objects.filter(external_id=ext_id, deleted=False).first()
        if frame is None:
            return
        frame.deleted = True
        frame.save(update_fields=["deleted", "updated"])
        self.forget(frame)

    def destroy(self, ext_id: str) -> None:
        """Permanently delete a frame with its status and states."""
        frame = Frame.objects.filter(external_id=ext_id).first()
        if frame is None:
            return
        frame.delete()
        self.forget(frame)

    def register(self, user_agent: str, ip: str) -> tuple[Frame, str]:
        """Creates a pending frame with its status row and its state row.

        Returns the frame and the plain credential. The caller puts the
        credential in the cookie; it is not stored anywhere else.
        """
        user_agent = (user_agent or "")[:MAX_USER_AGENT_LENGTH]
        device_type = device_type_from_user_agent(user_agent)
        label = dict(Frame.DEVICE_TYPE_CHOICES)[device_type]
        keep_awake, touch_enabled = FLAG_DEFAULTS[device_type]
        base_name = f"{label} ({browser_name(user_agent)})"
        credential = secrets.token_urlsafe(32)
        now = timezone.now()
        attempt = 0
        while True:
            attempt += 1
            try:
                with transaction.atomic():
                    frame = Frame.objects.create(
                        name=f"{base_name} {_name_suffix()}",
                        device_type=device_type,
                        keep_awake=keep_awake,
                        touch_enabled=touch_enabled,
                        credential_hash=hash_credential(credential),
                    )
                    FrameStatus.objects.create(
                        frame=frame,
                        last_seen=now,
                        last_ip=ip or None,
                        user_agent=user_agent or None,
                    )
                    frame.__dict__["_current_state"] = FrameState.objects.create(
                        frame=frame
                    )
                return frame, credential
            except IntegrityError:
                # The random name suffix was taken; try another one.
                if attempt >= _NAME_ATTEMPTS:
                    raise

    def approve(self, frame: Frame) -> bool:
        """Makes a pending frame active. Returns whether it changed.

        This is the one step that turns a pending frame into an active one:
        it adds an ``active`` state row with the time of the approval, and the
        frame's cached copy is dropped once the row is stored, so the frame's
        next request does not read an old ``pending`` copy. A frame that is
        not pending, for example a blocked one, is left as it is.

        The state is read from the database and not from the frame object,
        because a frame found from its cookie carries a cached state.
        """
        with transaction.atomic():
            newest = FrameState.objects.filter(frame=frame).newest_first().first()
            if newest is None or newest.state != FrameState.STATE_PENDING:
                return False
            FrameState.objects.create(
                frame=frame,
                state=FrameState.STATE_ACTIVE,
                approved_at=timezone.now(),
            )
        transaction.on_commit(lambda: self.forget(frame))
        return True

    def from_credential(self, credential: Optional[str]) -> Optional[Frame]:
        """The live frame holding this credential, or None.

        The frame is cached by credential hash together with its current
        state, so a known frame costs no database query on most requests.
        """
        if not credential or len(credential) > 128:
            return None
        digest = hash_credential(credential)
        key = f"{_FRAME_CACHE_PREFIX}{digest}"
        try:
            frame = cache.get(key)
        except Exception:
            logger.debug("Frame cache unavailable", exc_info=True)
            frame = None
            key = None
        if frame is None:
            frame = Frame.objects.filter(credential_hash=digest, deleted=False).first()
            if frame is None:
                return None
            frame.__dict__["_current_state"] = FrameState.objects.current_for(frame)
            if key:
                try:
                    cache.set(key, frame, timeout=_FRAME_CACHE_SECONDS)
                except Exception:
                    logger.debug("Frame cache unavailable", exc_info=True)
        return frame

    def replace(self, frame: Frame, data: dict, group) -> Frame:
        """Replace a frame's details, flags and group (complete PUT).

        The flags are stored as sent: a new device type does not reset them.
        The frame's cached copy is dropped, so its next request sees the
        change.

        Args:
            frame: The frame to change
            data: ``name``, ``description``, ``device_type``, ``keep_awake``,
                ``touch_enabled``
            group: The FrameGroup to join, or None for no group

        Raises:
            FrameNameTaken: another live frame has this name
        """
        if (
            Frame.objects.filter(name=data["name"], deleted=False)
            .exclude(pk=frame.pk)
            .exists()
        ):
            raise FrameNameTaken()
        for field in (
            "name",
            "description",
            "device_type",
            "keep_awake",
            "touch_enabled",
        ):
            setattr(frame, field, data[field])
        frame.group = group
        return self.update(frame)

    @staticmethod
    def forget(frame: Frame) -> None:
        """Drop the cached copy of a frame, so its next request reads it
        again. The cache keeps a frame for a few minutes by its credential."""
        try:
            cache.delete(f"{_FRAME_CACHE_PREFIX}{frame.credential_hash}")
        except Exception:
            logger.debug("Frame cache unavailable", exc_info=True)

    @staticmethod
    def stored_status(frame: Frame, raw: Optional[str]) -> Optional[dict]:
        """The status columns to store for this header, or None if none.

        Every column is present: a field the header did not send is null,
        so the row holds only the latest report. Keep-awake fields are
        dropped for a frame with keep_awake off.
        """
        status = parse_display_status(raw)
        if status is None:
            return None
        sent = dict(pair.split("=", 1) for pair in status.split(";"))
        fields = {column: None for column in STATUS_COLUMNS}
        kept = dict(GENERAL_FIELDS)
        if frame.keep_awake:
            kept.update(KEEP_AWAKE_FIELDS)
        for key, column in kept.items():
            if key in sent:
                fields[column] = sent[key]
        return fields

    def record_request(
        self, frame: Frame, ip: str, user_agent: str, raw_status: Optional[str]
    ) -> None:
        """Writes last-seen (at most once a minute) and any status change."""
        now = timezone.now()
        fields = self.stored_status(frame, raw_status)
        key = f"{_STATUS_CACHE_PREFIX}{frame.pk}"
        try:
            snapshot = cache.get(key)
        except Exception:
            # Without the cache every request would write; skip this one.
            logger.debug("Frame status cache unavailable", exc_info=True)
            return
        from_db = snapshot is None
        if from_db:
            snapshot = self._snapshot_from_db(frame)
            if snapshot is None:
                return

        updates = {}
        seen = snapshot["seen"]
        if seen is None or now - seen >= LAST_SEEN_INTERVAL:
            updates["last_seen"] = now
            updates["last_ip"] = ip or None
            updates["user_agent"] = (user_agent or "")[:MAX_USER_AGENT_LENGTH] or None
            snapshot["seen"] = now
        if fields is not None and fields != snapshot["fields"]:
            updates.update(fields)
            updates["reported_at"] = now
            snapshot["fields"] = fields
        if updates:
            FrameStatus.objects.filter(frame_id=frame.pk).update(**updates)
        # Nothing changed and the cached copy is still right: skip the write.
        # Last-seen changes at least once a minute while the frame polls, so
        # the key's expiry is still pushed back.
        if not updates and not from_db:
            return
        try:
            cache.set(key, snapshot, timeout=_STATUS_CACHE_SECONDS)
        except Exception:
            logger.debug("Frame status cache unavailable", exc_info=True)

    @staticmethod
    def _snapshot_from_db(frame: Frame) -> Optional[dict]:
        row = (
            FrameStatus.objects.filter(frame_id=frame.pk)
            .values("last_seen", *STATUS_COLUMNS)
            .first()
        )
        if row is None:
            return None
        fields = {column: row[column] for column in STATUS_COLUMNS}
        if all(value is None for value in fields.values()):
            fields = None
        return {"seen": row["last_seen"], "fields": fields}

    def list_for_api(
        self, state: Optional[str] = None, group: Optional[str] = None
    ) -> QuerySet[Frame]:
        """Live frames, pending first, then by name, with current states.

        ``state`` keeps frames whose current state has that value. ``group``
        keeps the frames of the group with that external id, or the frames
        with no group when it is ``"none"``.
        """
        queryset = _with_current_state(
            Frame.objects.filter(deleted=False).select_related("status", "group"),
            "pk",
        ).prefetch_related(
            Prefetch(
                "states",
                queryset=FrameState.objects.newest_first(),
                to_attr="_live_states",
            )
        )
        if state is not None:
            queryset = queryset.filter(_current_state_value=state)
        if group == "none":
            queryset = queryset.filter(group__isnull=True)
        elif group is not None:
            queryset = queryset.filter(group__external_id=group)
        return _ordered(queryset)

    def list_states_for_api(
        self, frame_ext_id: Optional[str] = None
    ) -> QuerySet[FrameState]:
        """States of live frames, newest first; ``frame_ext_id`` keeps one
        frame's states."""
        queryset = FrameState.objects.filter(frame__deleted=False)
        if frame_ext_id is not None:
            queryset = queryset.filter(frame__external_id=frame_ext_id)
        return queryset.newest_first().select_related("frame__group__config")

    def list_statuses_for_api(
        self, frame_ext_id: Optional[str] = None
    ) -> QuerySet[FrameStatus]:
        """Statuses of live frames, in the same order as ``list_for_api``."""
        queryset = FrameStatus.objects.filter(
            frame__deleted=False, deleted=False
        ).select_related("frame__group__config")
        if frame_ext_id is not None:
            queryset = queryset.filter(frame__external_id=frame_ext_id)
        return _ordered(_with_current_state(queryset, "frame_id"), prefix="frame__")

    @staticmethod
    def health(status: FrameStatus, refresh_interval_ms: int, now=None) -> str:
        """``stale``, ``asleep`` or ``ok``, worked out when read, never stored.

        Stale: unseen for longer than 3 photo refreshes, with a 120 s floor.
        Asleep: seen recently, but the page last said it was hidden.
        """
        now = now or timezone.now()
        limit = max(STALE_REFRESHES * refresh_interval_ms / 1000, STALE_FLOOR_SECONDS)
        if status.last_seen is None or (now - status.last_seen).total_seconds() > limit:
            return HEALTH_STALE
        if status.visibility == "hidden":
            return HEALTH_ASLEEP
        return HEALTH_OK
