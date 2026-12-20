import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from django.db import transaction
from django.db.models import (
    Case,
    IntegerField,
    ProtectedError,
    Q,
    QuerySet,
    Value,
    When,
)

from smplfrm.models import Config, FrameGroup
from smplfrm.settings import (
    SMPL_FRM_DISPLAY_CLOCK,
    SMPL_FRM_DISPLAY_DATE,
    SMPL_FRM_IMAGE_CACHE_TIMEOUT,
    SMPL_FRM_IMAGE_FILL_MODE,
    SMPL_FRM_IMAGE_REFRESH_INTERVAL,
    SMPL_FRM_IMAGE_TRANSITION_INTERVAL,
    SMPL_FRM_IMAGE_TRANSITION_TYPE,
    SMPL_FRM_IMAGE_ZOOM_EFFECT,
    SMPL_FRM_FORCE_DATE_FROM_PATH,
    SMPL_FRM_THEME,
    SMPL_FRM_TIMEZONE,
)
from smplfrm.themes import DEFAULT_THEME_ID, get_theme_map

from .base_service import BaseService
from .exceptions import InUse, Invalid, LimitExceeded

logger = logging.getLogger(__name__)

PRESETS_DIR = Path(__file__).resolve().parent.parent / "presets"
PRESET_PREFIX = "smplFrm "
# The main built-in preset has no suffix, so its name is the prefix alone.
PRESET_BASE_NAME = "smplFrm"
CONFIG_LIMIT = 10


def is_preset_name(name: str) -> bool:
    """Whether a config name belongs to a built-in (system-managed) preset."""
    return name == PRESET_BASE_NAME or name.startswith(PRESET_PREFIX)


class ConfigInUse(InUse):
    """A config cannot be deleted while a frame group shows it."""

    code = "config_in_use"

    # The detail names this many groups at most, so it stays short.
    MAX_NAMES = 5

    def __init__(self, group_names=()):
        group_names = list(group_names)
        names = ", ".join(group_names[: self.MAX_NAMES])
        if len(group_names) > self.MAX_NAMES:
            names += f" and {len(group_names) - self.MAX_NAMES} more"
        super().__init__(
            "A frame group shows this configuration. Point these groups at "
            f"another configuration first: {names}"
        )


class SourceConfigInvalid(Invalid):
    """``source_config`` must name a built-in preset."""

    code = "config_invalid"
    detail = "source_config must name a built-in preset configuration"


# Marks "leave the library filter as it is", since None means "no filter".
_KEEP = object()


class ConfigLimitExceeded(LimitExceeded):
    """Raised when creating a config would exceed CONFIG_LIMIT."""

    code = "config_limit_exceeded"
    detail = (
        f"Configuration limit of {CONFIG_LIMIT} reached. "
        "Delete an existing configuration first."
    )


# Fields to copy when applying a preset.
# library_filter and library_filter_enabled are copied here but never synced
# from the preset JSON files: a sync runs on every start and would reset the
# user's filter choice each time.
_PRESET_FIELDS = [
    "display_date",
    "display_clock",
    "image_refresh_interval",
    "image_transition_interval",
    "image_zoom_effect",
    "image_transition_type",
    "image_cache_timeout",
    "image_fill_mode",
    "force_date_from_path",
    "timezone",
    "plugins",
    "theme",
    "library_filter",
    "library_filter_enabled",
]

# Fields a read-only preset may change without being copied: which config
# is active, and which photos it shows. Neither is a display setting.
_PRESET_WRITABLE = ("is_active", "library_filter_enabled")


class ConfigService(BaseService):
    """Service for managing SmplFrm Settings."""

    def create(self, data: Dict[str, Any], source: Optional[Config] = None) -> Config:
        """Create a new custom config.

        Name is always generated server-side as custom-{timestamp}.
        If is_active=True, deactivates the current active config.

        With ``source``, the new config is the saved copy of that read-only
        preset: it takes the preset's ``is_active`` (the request's is
        ignored), and every frame group showing the preset moves to the
        copy, all in one transaction. So every frame that showed the preset
        shows the edit.

        Args:
            data: Config attributes (name is ignored/overwritten), and
                ``library_filter``: a LibraryFilter or None
            source: The preset being copied, or None

        Returns:
            The new Config instance

        Raises:
            ConfigLimitExceeded: If config limit exceeded; nothing changes
            SourceConfigInvalid: ``source`` is not a preset
        """
        if source is not None and not is_preset_name(source.name):
            raise SourceConfigInvalid()
        if Config.objects.filter(deleted=False).count() >= CONFIG_LIMIT:
            raise ConfigLimitExceeded()

        # Generate name server-side (ignore any client-provided name)
        data.pop("name", None)
        name = f"custom-{datetime.now().strftime('%Y%m%d%H%M%S')}"

        request_is_active = data.pop("is_active", False)
        if source is not None:
            request_is_active = source.is_active

        with transaction.atomic():
            if request_is_active:
                active = Config.objects.filter(is_active=True).first()
                if active:
                    active.is_active = False
                    active.save()

            config = Config(name=name, is_active=request_is_active, **data)
            config.save()
            if source is not None:
                FrameGroup.objects.filter(config=source).update(config=config)
        logger.info(f"Created custom config: {name}")
        return config

    def read(self, ext_id: str, deleted: bool = False) -> Config:
        """Retrieve settings by external ID.

        Args:
            ext_id: External identifier
            deleted: Whether to include soft-deleted records

        Returns:
            Config instance
        """
        return Config.objects.select_related("library_filter").get(
            external_id=ext_id, deleted=deleted
        )

    def list(self, **kwargs) -> QuerySet:
        """Return all non-deleted configs: active first, then managed, then custom."""
        return (
            Config.objects.filter(deleted=False)
            .select_related("library_filter")
            .annotate(
                sort_order=Case(
                    When(
                        Q(name=PRESET_BASE_NAME) | Q(name__startswith=PRESET_PREFIX),
                        then=Value(0),
                    ),
                    default=Value(1),
                    output_field=IntegerField(),
                )
            )
            .order_by("-is_active", "sort_order", "name")
        )

    def update(
        self,
        config: Config,
        validated_data: Dict[str, Any] = None,
        library_filter: Any = _KEEP,
    ) -> Config:
        """Update an existing Config record.

        For system-managed configs (smplFrm prefix), only activation, the
        library filter and the filtering switch can change; they choose
        photos, not display settings, so changing them makes no copy. For
        custom configs, all fields can be updated.

        Args:
            config: Config instance to update
            validated_data: Validated data from serializer. If None, saves config as-is.
            library_filter: The LibraryFilter to link, or None for every
                photo; left as it is when not given

        Returns:
            Updated Config instance

        Raises:
            PermissionDenied: If trying to modify system-managed config fields
        """
        from django.core.exceptions import PermissionDenied

        # Simple save when no validated_data provided (internal calls)
        if validated_data is None:
            config.save()
            return config

        request_is_active = validated_data.get("is_active")

        if library_filter is not _KEEP:
            config.library_filter = library_filter

        # System-managed configs: only allow activation and filter changes
        if is_preset_name(config.name):
            # Check if any fields other than the writable ones differ
            for field, value in validated_data.items():
                if field in _PRESET_WRITABLE:
                    continue
                if getattr(config, field) != value:
                    raise PermissionDenied("System-managed configs cannot be modified")

            if "library_filter_enabled" in validated_data:
                config.library_filter_enabled = validated_data["library_filter_enabled"]
            config.save()
            # Handle activation only
            if request_is_active is True and not config.is_active:
                return self.activate(config.external_id)
            return config

        # Custom config: apply all field updates
        for field, value in validated_data.items():
            if field != "is_active":
                setattr(config, field, value)

        config.save()

        # Handle activation after other updates
        if request_is_active is True and not config.is_active:
            return self.activate(config.external_id)

        return config

    def delete(self, ext_id: str) -> None:
        """Hard-delete a config by external ID.

        Raises:
            ConfigInUse: a frame group shows the config
        """
        config = Config.objects.get(external_id=ext_id)
        groups = self._group_names(config)
        if groups:
            raise ConfigInUse(groups)
        try:
            config.delete()
        except ProtectedError:
            # A group was created after the check; the database refused.
            raise ConfigInUse(self._group_names(config))

    @staticmethod
    def _group_names(config: Config) -> list:
        return list(
            FrameGroup.objects.filter(config=config)
            .order_by("name")
            .values_list("name", flat=True)
        )

    def destroy(self, ext_id: str) -> None:
        """Not supported for Config."""
        raise NotImplementedError("Config destruction not supported")

    def get_active(self) -> Tuple[Config, bool]:
        """Get or create the active config instance.

        Returns:
            Tuple of (Config instance, created flag)
        """
        config = Config.objects.filter(is_active=True).first()
        created = False
        if not config:
            config, created = Config.objects.get_or_create(
                name=PRESET_BASE_NAME, defaults={"is_active": True}
            )
            if not created:
                config.is_active = True
                config.save()
        logger.debug(f"Active config: {config.external_id}")
        return config, created

    def load_config(self) -> Config:
        """Load configuration from the database.

        On first creation, initializes config with environment variable values.
        Existing configs are returned as-is without modification.

        Returns:
            Config instance
        """
        config, created = self.get_active()
        if created:
            logger.info("Created new config from environment variables")
            config.display_date = SMPL_FRM_DISPLAY_DATE
            config.display_clock = SMPL_FRM_DISPLAY_CLOCK
            config.image_refresh_interval = SMPL_FRM_IMAGE_REFRESH_INTERVAL
            config.image_transition_interval = SMPL_FRM_IMAGE_TRANSITION_INTERVAL
            config.image_zoom_effect = SMPL_FRM_IMAGE_ZOOM_EFFECT
            config.image_transition_type = SMPL_FRM_IMAGE_TRANSITION_TYPE
            config.image_cache_timeout = SMPL_FRM_IMAGE_CACHE_TIMEOUT
            config.image_fill_mode = SMPL_FRM_IMAGE_FILL_MODE
            config.force_date_from_path = SMPL_FRM_FORCE_DATE_FROM_PATH
            config.timezone = SMPL_FRM_TIMEZONE
            if SMPL_FRM_THEME:
                theme_map = get_theme_map()
                if SMPL_FRM_THEME in theme_map:
                    config.theme = SMPL_FRM_THEME
                else:
                    logger.warning(
                        "SMPL_FRM_THEME=%r is not a registered theme, "
                        "falling back to default theme %r",
                        SMPL_FRM_THEME,
                        DEFAULT_THEME_ID,
                    )
                    config.theme = DEFAULT_THEME_ID
            config = self.update(config)

        return config

    def sync_presets(self) -> None:
        """Sync preset JSON files to the database.

        Reads all JSON files from the presets directory, creates or updates
        Config rows with the smplFrm prefix. Idempotent — safe to call on
        every startup. A preset file whose name is empty is the main preset,
        named just ``smplFrm``.
        """
        for path in sorted(PRESETS_DIR.glob("*.json")):
            data = json.loads(path.read_text())
            name = f"{PRESET_PREFIX}{data.pop('name')}".strip()
            config, created = Config.objects.get_or_create(
                name=name, defaults={**data, "is_active": False}
            )
            if not created:
                updated = False
                for field, value in data.items():
                    if getattr(config, field) != value:
                        setattr(config, field, value)
                        updated = True
                if updated:
                    config.save()
                    logger.info(f"Updated preset: {name}")
            else:
                logger.info(f"Created preset: {name}")

    def apply_preset(self) -> Config:
        """Create a custom copy of the current active config.

        Called by the save flow when the active config is system-managed.
        Creates a new custom config with the same field values and activates it.

        Returns:
            The new custom Config instance

        Raises:
            ValueError: If active config is already custom or limit exceeded
        """
        active, _ = self.get_active()

        if not is_preset_name(active.name):
            raise ValueError("Active config is already custom. Use PUT to update it.")

        if Config.objects.filter(deleted=False).count() >= CONFIG_LIMIT:
            raise ValueError(
                f"Config limit of {CONFIG_LIMIT} reached. "
                "Delete an existing config or select a custom one."
            )

        active.is_active = False
        active.save()

        name = f"custom-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        new_config = Config(name=name, is_active=True)
        for field in _PRESET_FIELDS:
            setattr(new_config, field, getattr(active, field))
        new_config.save()
        return new_config

    def activate(self, ext_id: str) -> Config:
        """Activate a config by external ID.

        Deactivates the current active config and activates the target.

        Args:
            ext_id: External ID of the config to activate

        Returns:
            The newly activated Config instance
        """
        active = Config.objects.filter(is_active=True).first()
        if active:
            active.is_active = False
            active.save()

        target = self.read(ext_id)
        target.is_active = True
        target.save()
        return target
