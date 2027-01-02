import logging

from django.conf import settings
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.generic import TemplateView
from smplfrm.services.frame_settings_resolver import FrameSettingsResolver
from smplfrm.services.frame_service import (
    COOKIE_MAX_AGE_SECONDS,
    COOKIE_NAME,
    FrameService,
)
from smplfrm.services.version_service import VersionService
from smplfrm.throttles import GlobalAnonThrottle
from smplfrm.themes import resolve

from smplfrm.settings import (
    SMPL_FRM_EXTERNAL_PORT,
    SMPL_FRM_HOST,
)


def format_image_formats(formats: list[str]) -> str:
    """Return the formats as the empty-library card reads them.

    ``["jpg", "jpeg", "png"]`` becomes ``".jpg, .jpeg or .png"``.
    """
    dotted = [f".{entry}" for entry in formats]
    if len(dotted) < 2:
        return "".join(dotted)
    return f"{', '.join(dotted[:-1])} or {dotted[-1]}"


logger = logging.getLogger(__name__)


@method_decorator(ensure_csrf_cookie, name="dispatch")
class IndexView(TemplateView):
    """The frame page. A browser without a valid frame cookie is registered
    here as a new pending frame and given its cookie. The page also sets the
    CSRF cookie, so the settings window can send its token on its first write
    even when the browser holds a login but lost that one cookie.

    Registering runs the same anonymous throttle as the API first: over the
    rate, the page still renders, but no frame is created and no cookie is
    set, so the browser tries again on its next load. A load with a valid
    cookie is not counted. A failed registration renders the page the same
    way. Only GET registers: HEAD requests come from monitors and link
    previews, which throw the cookie away.
    """

    template_name = "index.html"

    def get(self, request, *args, **kwargs):
        credential = None
        if request.frame is None and request.method == "GET":
            credential = self._register(request)
        response = super().get(request, *args, **kwargs)
        if credential is not None:
            response.set_cookie(
                COOKIE_NAME,
                credential,
                max_age=COOKIE_MAX_AGE_SECONDS,
                path="/",
                # From the configured address, not request.is_secure(): behind
                # a TLS proxy the app itself is reached over plain http.
                secure=settings.SMPL_FRM_PROTOCOL.startswith("https"),
                httponly=True,
                samesite="Lax",
            )
        return response

    def _register(self, request):
        """Registers a new frame and returns its credential, or None."""
        try:
            if not GlobalAnonThrottle().allow_request(request, self):
                return None
            request.frame, credential = FrameService().register(
                request.headers.get("User-Agent", ""),
                request.META.get("REMOTE_ADDR", ""),
            )
            return credential
        except Exception:
            # The page must still show photos; the browser tries again on its
            # next load.
            logger.error("Frame registration failed", exc_info=True)
            request.frame = None
            return None

    def get_context_data(self, **kwargs):
        from zoneinfo import available_timezones

        frame = self.request.frame
        config = FrameSettingsResolver().for_frame(frame)
        theme = resolve(config.theme)

        context = {
            # The frame's id is not a secret; the credential stays in the
            # HttpOnly cookie. Empty when registration was throttled.
            "frame_id": frame.external_id if frame else "",
            "keep_awake": str(frame.keep_awake if frame else True).lower(),
            "host": f"{settings.SMPL_FRM_PROTOCOL}{SMPL_FRM_HOST}",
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
