"""Helpers for the access tests: list the real routes, and report findings.

`walk_routes` reads the URL configuration the same way Django resolves a
request, so the list is what the server really answers and not a copy that
can drift.
"""

import re
import warnings

from django.urls import URLPattern, URLResolver, get_resolver

from smplfrm.route_manifest import DJANGO_ADMIN_PREFIX

# The router also publishes every API route again with a format suffix, such as
# /api/v1/images.json. The suffix pattern is recognised by this group name.
FORMAT_SUFFIX = re.compile(r"\(\?P<format>")
RECORD_ID = re.compile(r"\(\?P<external_id>\[\^/\.\]\+\)")

# Methods that follow GET and are not listed in the manifest.
FOLLOWS_GET = {"head", "options", "trace"}


class AccessReportWarning(UserWarning):
    """A finding from a report-only access check. It never fails a test."""


def report(check, lines):
    """Prints the findings of a check in the pytest warnings summary.

    Nothing is raised: the checks only show what a later release would deny.
    """
    if lines:
        text = f"{check}: {len(lines)} finding(s)\n" + "\n".join(
            f"  {line}" for line in lines
        )
        warnings.warn(text, AccessReportWarning, stacklevel=2)


def _walk(patterns, prefix=""):
    for pattern in patterns:
        if isinstance(pattern, URLResolver):
            yield from _walk(pattern.url_patterns, prefix + str(pattern.pattern))
        elif isinstance(pattern, URLPattern):
            yield prefix + str(pattern.pattern), pattern.callback


def _methods(callback):
    """The HTTP methods a route hands to a handler, in upper case."""
    actions = getattr(callback, "actions", None)
    if actions:
        return sorted(method.upper() for method in actions if method not in FOLLOWS_GET)
    view_class = getattr(callback, "view_class", None)
    if view_class is not None:
        return sorted(
            method.upper()
            for method in view_class.http_method_names
            if method not in FOLLOWS_GET and hasattr(view_class, method)
        )
    # shortcut: a plain function view is assumed to take GET only. The two
    # function views today (health, ready) are GET-only; read the decorator
    # when one with other methods is added.
    return ["GET"]


def _readable(raw):
    """Turns a router regular expression into the route a person would call."""
    route = RECORD_ID.sub("{id}", raw).replace("^", "").replace("$", "")
    return "/" + route


def walk_routes():
    """Returns ({(method, route)}, django_admin_count, format_suffix_count).

    The Django admin site and the format-suffix copies are counted, not listed.
    """
    found = set()
    admin_count = 0
    suffix_count = 0
    for raw, callback in _walk(get_resolver().url_patterns):
        if raw.startswith(DJANGO_ADMIN_PREFIX.lstrip("/")):
            admin_count += 1
        elif FORMAT_SUFFIX.search(raw):
            suffix_count += 1
        else:
            route = _readable(raw)
            for method in _methods(callback):
                found.add((method, route))
    return found, admin_count, suffix_count
