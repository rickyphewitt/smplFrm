"""GET /health (liveness) and GET /ready (readiness) for Docker.

Plain Django views, outside /api/v1: no authentication and no DRF throttle,
because Docker calls them before any token exists and every 30 s. They return
plain JSON, not JSON:API (see the probe line under "Protocol Exemptions" in
the API standard). Docker's HEALTHCHECK calls http://localhost:8321/ready;
"localhost" is always in ALLOWED_HOSTS (settings.py), whatever SMPL_FRM_HOST
is. External monitors should call /health: it is cheap and needs no
database or Redis.
"""

from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from smplfrm.services.health_service import ready_failures


@never_cache
@require_safe
def health(request):
    """200 while the web process answers. Touches no database or Redis."""
    return JsonResponse({"status": "ok"})


@never_cache
@require_safe
def ready(request):
    """200 when every check passes, else 503 naming the failed checks."""
    failed = ready_failures()
    if failed:
        return JsonResponse({"status": "unavailable", "failed": failed}, status=503)
    return JsonResponse({"status": "ok"})
