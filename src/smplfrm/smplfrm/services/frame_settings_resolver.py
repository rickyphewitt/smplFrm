"""Which config a frame shows: its theme, display options, plugins and filter.

Every path that serves a frame (the frame page, the image list, image
binaries, image metadata, preloading, plugins and frame health) asks this
resolver instead of reading the active config itself, so one place decides.

A frame in a group shows its group's config. A frame with no group, and a
caller with no frame at all, shows the active config.
"""

import hashlib
from typing import Dict, Optional

from smplfrm.models import Config, Frame, FrameGroup
from smplfrm.services.config_service import ConfigService
from smplfrm.services.version_service import VersionService


class FrameSettingsResolver:
    """Resolves the config for a frame, or for a caller with no frame.

    One resolver keeps each config it loaded, so code that resolves many
    frames in one request (a list of statuses) reads each config once.
    """

    def __init__(self):
        self._active: Optional[Config] = None
        self._by_group: Dict[int, Optional[Config]] = {}
        self._group_ext_ids: Dict[int, str] = {}
        self._versions: Dict[int, str] = {}

    def for_frame(self, frame: Optional[Frame]) -> Config:
        """The config ``frame`` shows.

        A grouped frame costs one query, the same as an ungrouped one: the
        group's config is read by the group id the frame holds. A group that
        no longer exists (the frame came from the cache just after its group
        was deleted) falls back to the active config.
        """
        group_id = frame.group_id if frame is not None else None
        if group_id is not None:
            group = _loaded_group(frame)
            if group is not None and group_id not in self._by_group:
                # A list that loaded the group with its config costs nothing.
                self._by_group[group_id] = group.config
                self._group_ext_ids[group_id] = group.external_id
            if group_id not in self._by_group:
                self._by_group[group_id] = (
                    Config.objects.select_related("library_filter")
                    .filter(frame_groups__pk=group_id)
                    .first()
                )
            config = self._by_group[group_id]
            if config is not None:
                return config
        if self._active is None:
            self._active = ConfigService().load_config()
        return self._active

    def for_config_id(self, ext_id: Optional[str]) -> Config:
        """The config a background job was queued for, by external id.

        A job runs with no request, so the request that queued it records
        the config the asking frame showed. With no id, or a config deleted
        since, the active config is used.
        """
        config = None
        if ext_id:
            config = (
                Config.objects.select_related("library_filter")
                .filter(external_id=ext_id, deleted=False)
                .first()
            )
        return config or self.for_frame(None)

    def settings_version(self, frame: Frame, app_version: Optional[str] = None) -> str:
        """A 16-hex fingerprint of what the frame page bakes in when it loads.

        It changes when the frame's resolved config is switched or saved,
        when the frame changes group, when one of its device flags is
        flipped, or when the server is upgraded. A frame that sees a new
        value reloads at its next photo change. It is worked out on read and
        never stored; it says only "same" or "different".
        """
        if frame.pk in self._versions:
            return self._versions[frame.pk]
        config = self.for_frame(frame)
        group_ext_id = "none"
        if frame.group_id is not None:
            if frame.group_id not in self._group_ext_ids:
                group = _loaded_group(frame)
                self._group_ext_ids[frame.group_id] = (
                    group.external_id
                    if group is not None
                    else FrameGroup.objects.filter(pk=frame.group_id)
                    .values_list("external_id", flat=True)
                    .first()
                    or "none"
                )
            group_ext_id = self._group_ext_ids[frame.group_id]
        parts = [
            config.external_id,
            config.updated.isoformat() if config.updated else "",
            group_ext_id,
            str(frame.keep_awake),
            str(frame.touch_enabled),
            app_version or VersionService().get_version(),
        ]
        version = hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]
        self._versions[frame.pk] = version
        return version


def _loaded_group(frame: Frame) -> Optional[FrameGroup]:
    """The frame's group with its config, when a query already loaded both
    (``select_related("group__config")``); None otherwise, so nothing is
    read here."""
    group = frame._state.fields_cache.get("group")
    if group is None or "config" not in group._state.fields_cache:
        return None
    return group
