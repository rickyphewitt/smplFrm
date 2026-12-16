from django.db import models

from smplfrm.models.base import ModelBase


class Frame(ModelBase):
    """One display: a browser on a device that opened the frame page.

    The browser proves which frame it is with a random credential kept in an
    HttpOnly cookie. Only the SHA-256 hash of that credential is stored here.
    """

    STATE_PENDING = "pending"
    STATE_ACTIVE = "active"
    STATE_BLOCKED = "blocked"
    STATE_CHOICES = [
        (STATE_PENDING, "Pending"),
        (STATE_ACTIVE, "Active"),
        (STATE_BLOCKED, "Blocked"),
    ]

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
    state = models.CharField(
        max_length=16, choices=STATE_CHOICES, default=STATE_PENDING
    )
    keep_awake = models.BooleanField(default=True)
    touch_enabled = models.BooleanField(default=True)
    # Hex SHA-256 of the cookie credential. Never serialized or logged.
    credential_hash = models.CharField(max_length=64, unique=True)
    approved_at = models.DateTimeField(null=True, blank=True)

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


class FrameState(ModelBase):
    """What a frame reads about itself, with its own id.

    One row per frame for now, created with the frame. The foreign key is
    not unique on purpose, so past states can be kept later as more rows.
    The state, name and flags themselves are read from the frame.
    """

    frame = models.ForeignKey(Frame, on_delete=models.CASCADE, related_name="states")

    class Meta:
        db_table = "frame_state"
