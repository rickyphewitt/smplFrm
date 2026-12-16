"""Which config a frame shows: its theme, display options, plugins and filter.

Every path that serves a frame (the frame page, the image list, image
binaries, image metadata, preloading, plugins and frame health) asks this
resolver instead of reading the active config itself, so one place decides.
"""

from typing import Optional

from smplfrm.models import Config, Frame
from smplfrm.services.config_service import ConfigService


class FrameSettingsResolver:
    """Resolves the config for a frame, or for a caller with no frame.

    One resolver keeps the config it loaded, so code that resolves many
    frames in one request (a list of statuses) reads it once.
    """

    def __init__(self):
        self._active: Optional[Config] = None

    def for_frame(self, frame: Optional[Frame]) -> Config:
        """The config ``frame`` shows. A caller with no frame (a browser
        without a frame cookie, a background job) gets the active config.

        shortcut: every frame resolves to the active config until frame
        groups exist; then a grouped frame resolves to its group's config.
        """
        if self._active is None:
            self._active = ConfigService().load_config()
        return self._active
