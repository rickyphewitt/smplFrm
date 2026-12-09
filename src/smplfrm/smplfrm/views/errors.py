"""Custom error handlers.

https://docs.djangoproject.com/en/stable/topics/http/views/#customizing-error-views
"""

import logging

from django.conf import settings
from django.core.exceptions import DisallowedHost
from django.http import HttpResponseBadRequest
from django.utils.html import escape
from django.views import defaults

logger = logging.getLogger(__name__)

# A DNS name is at most 253 characters (RFC 1035), plus ":" and a 5-digit
# port. Anything longer is not a real host, so cutting it keeps the log line
# and the page small without losing anything useful.
MAX_HOST_LENGTH = 259

WRONG_HOST_PAGE = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8">'
    "<title>Wrong address</title></head><body><p>"
    "smplFrm does not answer to '{host}'. "
    "Open the address set in SMPL_FRM_HOST, or change it."
    "</p></body></html>"
)


def bad_request(request, exception):
    """Explain a rejected host; leave every other 400 to Django's default."""
    if not isinstance(exception, DisallowedHost):
        return defaults.bad_request(request, exception)

    # request.get_host() raises DisallowedHost again, so read the raw header.
    host = request.META.get("HTTP_HOST", "")[:MAX_HOST_LENGTH]
    # The header is client input: drop control characters so it cannot
    # forge extra log lines.
    log_host = "".join(c if c.isprintable() else "?" for c in host)
    logger.warning(
        "Rejected host '%s'. Screens must open the name in SMPL_FRM_HOST "
        "(now '%s'). Set SMPL_FRM_HOST in config.env.",
        log_host,
        settings.SMPL_FRM_HOST,
    )
    return HttpResponseBadRequest(WRONG_HOST_PAGE.format(host=escape(host)))
