"""Report-only access checks.

Each check prints what a later release, which will deny callers without the
right access, would reject or find out of line. A finding never fails a test
and none of the checks changes how a route answers. Findings appear in the
pytest warnings summary; run with `-s` to also see one line per route.

1. Every route and method the server answers is in the route manifest, and
   every manifest row is a real route.
2. The anonymous routes are exactly a fixed, short list written out below.
3. What each list and read route answers today to an unknown caller, set
   against what the manifest says it should answer. Record and write routes
   are not measured; the check's docstring says why.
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
    ("POST", "/api/v1/login"),
    ("POST", "/api/v1/setups"),
]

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
    routed, _suffix_count = walk_routes()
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
def test_what_each_open_read_route_answers_with_no_credentials():
    """Check 3: lists the list and read routes an unknown caller can open today.

    Each GET route that has no record id in its path is called once by a fresh
    client, so it carries no cookie from an earlier call: it is an unknown
    caller. A route the manifest does not mark anonymous is a route a later
    release would answer 401; the finding shows what it answers today (200
    means it is open).

    Routes with a record id and every write are not called, and say nothing
    about whether a route is open. A record route answers 403 for an id it does
    not know, whoever asks, and a write with an empty body answers 400 or 405
    before any question of access. Opening them needs a real record per type
    and a real body, which is left to the release that denies callers.

    Nothing here fails: an error raised by a view is caught and printed as a
    finding. The readiness check is replaced so the test does not need Redis.
    """
    measured = Counter()
    lines = []
    for row in ROUTES:
        label = f"{row.method:6} {row.route:50} {row.scope:9}"
        if row.method != "GET" or "{id}" in row.route:
            print(f"{label} not measured (record or write route)")
            continue
        client = APIClient(raise_request_exception=False)
        try:
            with mock.patch("smplfrm.views.health.ready_failures", return_value=[]):
                status = client.get(row.route).status_code
        except Exception as error:
            lines.append(f"{row.method} {row.route}: raised {error!r}")
            continue
        print(f"{label} answers {status} today")
        if status >= 500:
            lines.append(f"{row.method} {row.route}: answers {status}, the view failed")
        elif row.scope == ANONYMOUS:
            if status in (401, 403):
                lines.append(
                    f"{row.method} {row.route}: anonymous but answers {status}"
                )
        else:
            measured[status] += 1
    lines += [
        f"would be denied; answers {status} today: {count} route(s)"
        for status, count in sorted(measured.items())
    ]
    report("read routes a later release would deny with 401", lines)


def test_routes_with_an_exception_are_listed():
    """Lists every row that is stricter than it looks, so enforcement sees it."""
    lines = [
        f"{row.method} {row.route} is {row.scope}, but a frame may send: "
        + ", ".join(row.frame_may_send)
        for row in ROUTES
        if row.frame_may_send
    ]
    lines += [
        f"{row.method} {row.route} is {row.scope}, but a setup grant may call it"
        for row in ROUTES
        if row.setup_grant_may_call
    ]
    report("routes with an exception", lines)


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


def test_each_source_pattern_matches_the_mistake_it_looks_for():
    """A pattern that silently stopped matching would switch the scan off."""
    samples = {
        "AllowAny": "from rest_framework.permissions import AllowAny",
        "empty permission_classes": "    permission_classes = []",
        "empty authentication_classes": "    authentication_classes = ()",
        "csrf_exempt": "@csrf_exempt",
    }
    assert set(samples) == set(SOURCE_PATTERNS)
    for name, line in samples.items():
        assert SOURCE_PATTERNS[name].search(line), name
    # A normal line, and a list that is not empty, must not match.
    for line in (
        "    permission_classes = [IsAdmin]",
        "    authentication_classes = (FrameAuthentication,)",
        "class Images(viewsets.ModelViewSet):",
    ):
        for name, pattern in SOURCE_PATTERNS.items():
            assert not pattern.search(line), (name, line)
