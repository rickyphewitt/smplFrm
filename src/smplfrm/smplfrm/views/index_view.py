from django.conf import settings
from django.views.generic import TemplateView
from smplfrm.services.config_service import ConfigService
from smplfrm.services.version_service import VersionService
from smplfrm.themes import resolve

from smplfrm.settings import (
    SMPL_FRM_EXTERNAL_PORT,
    SMPL_FRM_HOST,
    SMPL_FRM_PROTOCOL,
)


def format_image_formats(formats: list[str]) -> str:
    """Return the formats as the empty-library card reads them.

    ``["jpg", "jpeg", "png"]`` becomes ``".jpg, .jpeg or .png"``.
    """
    dotted = [f".{entry}" for entry in formats]
    if len(dotted) < 2:
        return "".join(dotted)
    return f"{', '.join(dotted[:-1])} or {dotted[-1]}"


class IndexView(TemplateView):
    template_name = "index.html"

    def get_context_data(self, **kwargs):
        from zoneinfo import available_timezones

        config = ConfigService().load_config()
        theme = resolve(config.theme)

        context = {
            "host": f"{SMPL_FRM_PROTOCOL}{SMPL_FRM_HOST}",
            "port": SMPL_FRM_EXTERNAL_PORT,
            "config_id": config.external_id,
            "config_name": config.name,
            "refresh_interval": config.image_refresh_interval,
            "transition_interval": config.image_transition_interval,
            "display_date": str(config.display_date).lower(),
            "display_clock": str(config.display_clock).lower(),
            "image_zoom_effect": str(config.image_zoom_effect).lower(),
            "image_transition_type": config.image_transition_type,
            "plugins": config.plugins,
            "timezones": sorted(available_timezones()),
            "version": VersionService().get_version(),
            "theme_stylesheet": theme.stylesheet,
            "theme_preload_fonts": theme.preload_fonts,
            # Shown on the empty-library card. Rendered server-side so library
            # paths never appear in an API response.
            "library_dirs": settings.SMPL_FRM_LIBRARY_DIRS,
            "image_formats": format_image_formats(settings.SMPL_FRM_IMAGE_FORMATS),
        }

        return context
