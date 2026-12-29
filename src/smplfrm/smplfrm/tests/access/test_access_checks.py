"""Report-only access checks.

Each check prints what a later release, which will deny callers without the
right access, would reject or find out of line. None of them fails the build
and none changes how a route answers. Findings appear in the pytest warnings
summary; run with `-s` to also see one line per route.

1. Every route and method the server answers is in the route manifest, and
   every manifest row is a real route.
2. The anonymous routes are exactly a fixed, short list written out below.
3. What each route answers today to a caller with no credentials, set against
   what the manifest says it should answer.
4. Deny by default: the settings and the views do not open a route to everyone
   by accident.
"""

import re
from collections import Counter
from pathlib import Path
from unittest import mock

import pytest
from django.conf import settings
from rest_framework.test import APIClient

from smplfrm.route_manifest import (
    ANONYMOUS,
    ROUTES,
    SERVED_OUTSIDE_URL_CONF,
)
from smplfrm.tests.access.route_walker import report, walk_routes

# Written out on purpose: opening a route to everyone must show up as a change
# to this list in a code review, not only as a new row in the manifest.
ANONYMOUS_ROUTES = [
    ("GET", "/"),
    ("GET", "/health"),
    ("GET", "/ready"),
    ("GET", "/static/"),
]

# A made-up id. Routes that look a record up answer 403 for an id they do not
# know, so this never touches a real record.
UNKNOWN_ID = "0123456789abcdef"

APP_ROOT = Path(settings.BASE_DIR) / "smplfrm"
SOURCE_PATTERNS = {
    "AllowAny": re.compile(r"\bAllowAny\b"),
    "empty permission_classes": re.compile(
        r"permission_classes\s*=\s*(\[\s*\]|\(\s*\))"
    ),
    "empty authentication_classes": re.compile(
        r"authentication_classes\s*=\s*(\[\s*\]|\(\s*\))"
    ),
    "csrf_exempt": re.compile(r"\bcsrf_exempt\b"),
}


def test_every_route_has_a_scope():
    """Check 1: the manifest and the real routes list the same method and path."""
    routed, _admin_count, _suffix_count = walk_routes()
    listed = {(row.method, row.route) for row in ROUTES}
    lines = [
        f"routed but not in the manifest: {m} {r}" for m, r in sorted(routed - listed)
    ]
    lines += [
        f"in the manifest but not routed: {m} {r}" for m, r in sorted(listed - routed)
    ]
    report("route manifest", lines)


def test_the_anonymous_list_is_short_and_fixed():
    """Check 2: the manifest opens exactly the routes in ANONYMOUS_ROUTES."""
    open_rows = {
        (row.method, row.route)
        for row in [*ROUTES, *SERVED_OUTSIDE_URL_CONF]
        if row.scope == ANONYMOUS
    }
    expected = set(ANONYMOUS_ROUTES)
    lines = [
        f"anonymous in the manifest, not in the list: {m} {r}"
        for m, r in sorted(open_rows - expected)
    ]
    lines += [
        f"in the list, not anonymous in the manifest: {m} {r}"
        for m, r in sorted(expected - open_rows)
    ]
    report("anonymous routes", lines)


@pytest.mark.django_db
def test_what_each_route_answers_with_no_credentials():
    """Check 3: lists the routes a later release would answer 401 to.

    Every route is called once with no cookie and no login, so the numbers
    show what an unknown caller can do today. Nothing here is a failure.
    The readiness check is replaced so the test does not need Redis.
    """
    client = APIClient()
    today = Counter()
    for row in ROUTES:
        path = row.route.replace("{id}", UNKNOWN_ID)
        with mock.patch("smplfrm.views.health.ready_failures", return_value=[]):
            response = client.generic(row.method, path)
        status = response.status_code
        if row.scope == ANONYMOUS:
            outcome = "anonymous route, answers %d" % status
            if status in (401, 403):
                report(
                    "anonymous route is denied", [f"{row.method} {row.route}: {status}"]
                )
        else:
            outcome = "would be denied (401), answers %d today" % status
            today[status] += 1
        print(f"{row.method:6} {row.route:50} {row.scope:9} {outcome}")
    lines = [
        f"answers {status} today: {count} route(s)"
        for status, count in sorted(today.items())
    ]
    report("routes a later release would deny with 401", lines)


def test_deny_by_default_holds():
    """Check 4: the default permission and the source have no open door."""
    lines = []
    default = settings.REST_FRAMEWORK.get("DEFAULT_PERMISSION_CLASSES")
    if not default:
        lines.append("DEFAULT_PERMISSION_CLASSES is not set, so DRF allows everyone")
    elif any("AllowAny" in str(name) for name in default):
        lines.append(f"DEFAULT_PERMISSION_CLASSES allows everyone: {default}")
    for path in sorted(APP_ROOT.rglob("*.py")):
        relative = path.relative_to(APP_ROOT)
        if "tests" in relative.parts or "migrations" in relative.parts:
            continue
        text = path.read_text(encoding="utf-8")
        for name, pattern in SOURCE_PATTERNS.items():
            for match in pattern.finditer(text):
                line_number = text.count("\n", 0, match.start()) + 1
                lines.append(f"{name} in {relative}:{line_number}")
    report("deny by default", lines)
