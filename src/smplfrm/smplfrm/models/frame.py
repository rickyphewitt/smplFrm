from django.db import models

from smplfrm.models.base import ModelBase


class FrameGroup(ModelBase):
    """A named set of frames that all show one config.

    A frame belongs to at most one group; a frame with no group shows the
    active config. Several groups may share a config. Groups are removed
    with a hard delete, and their frames become ungrouped, so the
    ``deleted`` column from ``ModelBase`` is never set.
    """

    name = models.CharField(max_length=100, unique=True)
    # A config a group shows cannot be deleted while the group exists.
    config = models.ForeignKey(
        "smplfrm.Config", on_delete=models.PROTECT, related_name="frame_groups"
    )

    class JSONAPIMeta:
        # The resource type a relationship to a group names.
        resource_name = "frame_groups"

    class Meta:
        db_table = "frame_group"


class Frame(ModelBase):
    """One display: a browser on a device that opened the frame page.

    The browser proves which frame it is with a random credential kept in an
    HttpOnly cookie. Only the SHA-256 hash of that credential is stored here.
    Whether the frame is pending, active or blocked lives on its newest
    ``FrameState`` row (see ``current_state``).
    """

    DEVICE_PHONE = "phone"
    DEVICE_TABLET = "tablet"
    DEVICE_DESKTOP = "desktop"
    DEVICE_TV = "tv"
    DEVICE_UNKNOWN = "unknown"
    DEVICE_TYPE_CHOICES = [
        (DEVICE_PHONE, "Phone"),
        (DEVICE_TABLET, "Tablet"),
        (DEVICE_DESKTOP, "Desktop"),
        (DEVICE_TV, "TV"),
        (DEVICE_UNKNOWN, "Unknown"),
    ]

    name = models.CharField(max_length=100)
    description = models.CharField(max_length=200, blank=True, default="")
    device_type = models.CharField(
        max_length=16, choices=DEVICE_TYPE_CHOICES, default=DEVICE_UNKNOWN
    )
    keep_awake = models.BooleanField(default=True)
    touch_enabled = models.BooleanField(default=True)
    # The group whose config this frame shows; null shows the active config.
    group = models.ForeignKey(
        FrameGroup,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="frames",
    )
    # Hex SHA-256 of the cookie credential. Never serialized or logged.
    credential_hash = models.CharField(max_length=64, unique=True)

    class JSONAPIMeta:
        # The resource type a relationship to a frame names.
        resource_name = "frames"

    class Meta:
        db_table = "frame"
        constraints = [
            # Only live frames reserve a name, so a removed frame's name can
            # be used again.
            models.UniqueConstraint(
                fields=["name"],
                condition=models.Q(deleted=False),
                name="uniq_frame_name",
            ),
        ]

    @property
    def current_state(self):
        """This frame's current state: its newest live ``FrameState`` row."""
        return FrameState.objects.current_for(self)


class FrameStatus(ModelBase):
    """The latest status one frame reported, one row per frame.

    Kept apart from ``Frame`` because it changes on nearly every request,
    while frame details change rarely. Each status column holds the latest
    value of one ``X-Smplfrm-Display`` field, or null when never reported.
    Only the latest value is kept: there is no history.
    """

    frame = models.OneToOneField(Frame, on_delete=models.CASCADE, related_name="status")
    last_seen = models.DateTimeField(null=True, blank=True)
    # The direct peer address; proxy headers are not trusted.
    last_ip = models.CharField(max_length=45, null=True, blank=True)
    user_agent = models.CharField(max_length=512, null=True, blank=True)
    # When any status field below last changed.
    reported_at = models.DateTimeField(null=True, blank=True)

    # Kept for every frame.
    fullscreen = models.CharField(max_length=16, null=True, blank=True)
    display_mode = models.CharField(max_length=16, null=True, blank=True)
    visibility = models.CharField(max_length=16, null=True, blank=True)

    # Kept only for frames with keep_awake on.
    wake_lock_api = models.CharField(max_length=16, null=True, blank=True)
    # "refused:" or "blocked:" plus an error name of up to 40 letters.
    lock = models.CharField(max_length=48, null=True, blank=True)
    video = models.CharField(max_length=48, null=True, blank=True)
    video_time = models.CharField(max_length=16, null=True, blank=True)
    video_muted = models.CharField(max_length=16, null=True, blank=True)
    video_loop = models.CharField(max_length=16, null=True, blank=True)
    video_visible = models.CharField(max_length=16, null=True, blank=True)
    video_pip = models.CharField(max_length=16, null=True, blank=True)

    class Meta:
        db_table = "frame_status"


class FrameStateQuerySet(models.QuerySet):
    def newest_first(self):
        """Live states, newest first: created time, then id for a tie."""
        return self.filter(deleted=False).order_by("-created", "-pk")

    def current_for(self, frame):
        """The frame's current state, or None.

        Uses the state kept on the frame object when there is one (set when
        the frame is cached, or by a list prefetch), so a cached frame costs
        no query.
        """
        if "_current_state" in frame.__dict__:
            return frame.__dict__["_current_state"]
        prefetched = getattr(frame, "_live_states", None)
        if prefetched is not None:
            return prefetched[0] if prefetched else None
        return self.filter(frame=frame).newest_first().first()


class FrameState(ModelBase):
    """One state of a frame: pending, active or blocked.

    A state change adds a new row, so past states can be kept; the newest
    live row is the frame's current state. The foreign key is not unique on
    purpose. Registration creates the first row, pending.
    """

    STATE_PENDING = "pending"
    STATE_ACTIVE = "active"
    STATE_BLOCKED = "blocked"
    STATE_CHOICES = [
        (STATE_PENDING, "Pending"),
        (STATE_ACTIVE, "Active"),
        (STATE_BLOCKED, "Blocked"),
    ]

    frame = models.ForeignKey(Frame, on_delete=models.CASCADE, related_name="states")
    state = models.CharField(
        max_length=16, choices=STATE_CHOICES, default=STATE_PENDING
    )
    approved_at = models.DateTimeField(null=True, blank=True)

    objects = FrameStateQuerySet.as_manager()

    class Meta:
        db_table = "frame_state"
