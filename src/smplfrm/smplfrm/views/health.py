"""GET /health (liveness) and GET /ready (readiness) for Docker (#323).

Plain Django views, outside /api/v1: no authentication and no DRF throttle,
because Docker calls them before any token exists and every 30 s. Docker's
HEALTHCHECK calls http://localhost:8321/ready; "localhost" is always in
ALLOWED_HOSTS (settings.py), whatever SMPL_FRM_HOST is.
"""

from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from smplfrm.services.health_service import HealthService


@never_cache
@require_safe
def health(request):
    """200 while the web process answers. Touches no database or Redis."""
    return JsonResponse({"status": "ok"})


@never_cache
@require_safe
def ready(request):
    """200 when every check passes, else 503 naming the failed checks."""
    failed = HealthService().failed_checks()
    if failed:
        return JsonResponse({"status": "unavailable", "failed": failed}, status=503)
    return JsonResponse({"status": "ok"})
