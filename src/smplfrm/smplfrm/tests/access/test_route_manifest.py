"""The route manifest is well formed.

These checks are about the manifest file itself, so they hold whatever routes
the server has. Whether the manifest matches the server is reported by the
access checks, which never fail.
"""

from smplfrm import route_manifest
from smplfrm.route_manifest import ADMIN, ANONYMOUS, DISPLAY, ROUTES, SCOPES, USER
from smplfrm.tests.access.route_walker import walk_routes


def test_every_row_has_a_known_scope_and_method():
    for row in ROUTES:
        assert row.scope in SCOPES, row
        assert row.method in {"GET", "POST", "PUT", "PATCH", "DELETE"}, row


def test_no_route_and_method_is_listed_twice():
    keys = [(row.method, row.route) for row in ROUTES]
    assert len(keys) == len(set(keys))


def test_only_display_rows_are_marked_own():
    own_rows = [row for row in ROUTES if row.own]
    assert own_rows
    assert all(row.scope == DISPLAY for row in own_rows)


def test_routes_outside_the_url_conf_are_anonymous_files():
    assert [row.scope for row in route_manifest.SERVED_OUTSIDE_URL_CONF] == [ANONYMOUS]


def test_an_exception_is_set_only_on_an_admin_row():
    """A frame exception makes no sense on a row that already lets frames in."""
    rows = [row for row in ROUTES if row.frame_may_send]
    assert [(row.method, row.route) for row in rows] == [("POST", "/api/v1/tasks")]
    assert all(row.scope == ADMIN for row in rows)


def test_the_walker_finds_the_routes_of_the_running_server():
    """Guards the reports against silently checking an empty list."""
    found, _admin_count, suffix_count = walk_routes()
    assert ("GET", "/api/v1/images/{id}/display") in found
    assert ("GET", "/api/v1/plugins/spotify/status") in found
    assert ("GET", "/health") in found
    assert suffix_count > 0


def test_logged_in_client_is_an_administrator(logged_in_client):
    """The shared fixture signs in a user that holds the admin role."""
    response = logged_in_client.get("/api/v1/themes")
    assert response.status_code == 200
    user = response.wsgi_request.user
    assert user.is_authenticated
    assert user.groups.filter(name="admin").exists()
    assert not user.is_staff and not user.is_superuser


def test_the_session_routes_have_their_scopes():
    """Login is open; every other session route needs a login."""
    scopes = {(row.method, row.route): row.scope for row in ROUTES}
    assert scopes[("POST", "/api/v1/login")] == ANONYMOUS
    for key in [
        ("POST", "/api/v1/logout"),
        ("GET", "/api/v1/sessions"),
        ("DELETE", "/api/v1/sessions/{id}"),
    ]:
        assert scopes[key] == USER, key
