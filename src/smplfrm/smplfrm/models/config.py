from django.db import models

from smplfrm.models.base import ModelBase
from smplfrm.themes import DEFAULT_THEME_ID


class Config(ModelBase):
    """User configuration settings for smplFrm."""

    name = models.CharField(max_length=100, unique=True)
    description = models.CharField(max_length=200, default="", blank=True)
    is_active = models.BooleanField(default=False)

    # Display Elements
    display_date = models.BooleanField(default=True)
    display_clock = models.BooleanField(default=True)

    # Image Display & Timing
    image_refresh_interval = models.PositiveIntegerField(default=30000)
    image_transition_interval = models.PositiveIntegerField(default=10000)
    image_zoom_effect = models.BooleanField(default=True)
    image_transition_type = models.CharField(
        max_length=20,
        default="random",
        choices=[
            ("random", "Random"),
            ("fade", "Fade"),
            ("slide-left", "Slide Left"),
            ("slide-right", "Slide Right"),
            ("zoom", "Zoom"),
            ("none", "None"),
        ],
    )

    # Cache
    image_cache_timeout = models.PositiveIntegerField(default=300)

    # Image Processing
    image_fill_mode = models.CharField(
        max_length=20,
        default="blur",
        choices=[
            ("blur", "Blur"),
            ("border", "Border"),
            ("zoom_to_fill", "Zoom to Fill"),
        ],
    )
    force_date_from_path = models.BooleanField(default=True)

    # General
    timezone = models.CharField(max_length=50, default="America/Los_Angeles")
    plugins = models.JSONField(default=list, blank=True)

    # Theme
    # Deliberately no model-level `choices`: validation lives in the
    # serializer against the theme registry so a new theme needs no
    # migration. See ai/architecture.md Theme System.
    theme = models.CharField(max_length=50, default=DEFAULT_THEME_ID)

    # Library filter
    # The filter this config's frames use. A filter that a config links
    # cannot be deleted.
    library_filter = models.ForeignKey(
        "smplfrm.LibraryFilter",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="configs",
    )
    # The filtering switch. Turning it off keeps the link, so turning it on
    # again needs nothing else. The filter applies only when this is on and
    # a filter is linked; otherwise every photo is shown.
    library_filter_enabled = models.BooleanField(default=False)

    @property
    def shown_library_filter_id(self):
        """Primary key of the filter that decides the photos, or None when
        every photo is shown."""
        return self.library_filter_id if self.library_filter_enabled else None

    class JSONAPIMeta:
        # The resource type a relationship to a config names.
        resource_name = "configs"

    class Meta:
        db_table = "config"
        constraints = [
            models.UniqueConstraint(
                fields=["is_active"],
                condition=models.Q(is_active=True),
                name="unique_active_config",
            ),
        ]
