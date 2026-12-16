"""Every /api/v1 route declares exactly one access scope.

The scopes live in ``smplfrm.views.access``. Future user login changes only
``AdminAccess``, so a route that forgets its scope would silently stay open;
this test lists every route and fails on one without a scope.
"""

import re

from django.test import SimpleTestCase
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.views import APIView

from smplfrm.views.access import (
    AccessScope,
    AdminAccess,
    DisplayAccess,
    FrameSelfAccess,
)


def api_routes():
    """(route, view class) for every URL pattern under /api/v1/."""

    def walk(patterns, prefix):
        for pattern in patterns:
            route = prefix + str(pattern.pattern)
            if isinstance(pattern, URLResolver):
                yield from walk(pattern.url_patterns, route)
            elif isinstance(pattern, URLPattern):
                yield route, getattr(pattern.callback, "cls", None)

    return [
        (route, view)
        for route, view in walk(get_resolver().url_patterns, "")
        if route.startswith("api/v1/")
    ]


def scopes_of(view_class):
    return [
        permission
        for permission in view_class.permission_classes
        if isinstance(permission, type) and issubclass(permission, AccessScope)
    ]


class TestRouteScopes(SimpleTestCase):
    def test_route_list_is_not_empty(self):
        routes = {route for route, _ in api_routes()}
        self.assertTrue(any("frames" in route for route in routes))
        self.assertTrue(any("plugins/" in route for route in routes))
        # The frame reads its state from the collection, with a filter.
        self.assertIn("api/v1/^frame_states$", routes)

    def test_every_api_route_declares_exactly_one_scope(self):
        for route, view_class in api_routes():
            with self.subTest(route):
                self.assertIsNotNone(view_class, "not a DRF view")
                self.assertTrue(issubclass(view_class, APIView))
                self.assertEqual(len(scopes_of(view_class)), 1)

    def test_display_routes_use_the_display_scope(self):
        expected = {
            "images": DisplayAccess,
            "images_metadata": DisplayAccess,
            "frame_states": FrameSelfAccess,
            "frames": AdminAccess,
            "frame_statuses": AdminAccess,
            "configs": AdminAccess,
        }
        seen = {}
        for route, view_class in api_routes():
            # Router patterns read like "api/v1/^frames/(?P<external_id>...)$".
            name = re.split(r"[/$.\\]", route.removeprefix("api/v1/^"))[0]
            if name in expected:
                seen[name] = scopes_of(view_class)[0]
        self.assertEqual(seen, expected)
