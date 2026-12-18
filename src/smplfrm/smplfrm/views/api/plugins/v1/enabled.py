"""Whether a plugin is on for the frame that asks.

Plugins know nothing about frames or configs. A config's ``plugins`` list
says which plugins its frames show, and a frame shows its group's config,
else the active config. Every plugin route asks this before it uses its
plugin, and answers its usual "not set up" response when it is off.
"""

from smplfrm.services.frame_settings_resolver import FrameSettingsResolver


def plugin_enabled_for(request, name: str) -> bool:
    """True when the config the asking frame shows turns plugin ``name`` on.

    A request with no frame cookie uses the active config.
    """
    frame = getattr(request, "frame", None)
    return name in FrameSettingsResolver().for_frame(frame).plugins
