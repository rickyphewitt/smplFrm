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
    found, suffix_count = walk_routes()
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


def test_the_setup_user_and_password_routes_have_their_scopes():
    """Trading the code is open; the rest of setup and the users routes are not."""
    scopes = {(row.method, row.route): row.scope for row in ROUTES}
    assert scopes[("POST", "/api/v1/setups")] == ANONYMOUS
    assert scopes[("GET", "/api/v1/users")] == ADMIN
    assert scopes[("POST", "/api/v1/users")] == ADMIN
    assert scopes[("GET", "/api/v1/users/{id}")] == USER
    assert scopes[("PUT", "/api/v1/passwords/{id}")] == USER


def test_only_the_two_setup_writes_may_be_called_with_a_setup_grant():
    """The field says a caller with no login may still make the call. It marks
    the account write and the password write of first-run setup and nothing
    else: reading users stays a plain administrator route."""
    marked = [(row.method, row.route) for row in ROUTES if row.setup_grant_may_call]
    assert sorted(marked) == [
        ("POST", "/api/v1/users"),
        ("PUT", "/api/v1/passwords/{id}"),
    ]
    scopes = {(row.method, row.route): row.scope for row in ROUTES}
    assert scopes[("GET", "/api/v1/users")] == ADMIN
    assert not [
        row for row in ROUTES if row.setup_grant_may_call and row.frame_may_send
    ]


def test_the_roles_routes_are_administrator_reads():
    scopes = {(row.method, row.route): row.scope for row in ROUTES}
    assert scopes[("GET", "/api/v1/roles")] == ADMIN
    assert scopes[("GET", "/api/v1/roles/{id}")] == ADMIN
    assert not [row for row in ROUTES if "/roles" in row.route and row.method != "GET"]


def test_every_new_route_is_in_the_manifest_and_nothing_else_is_missing():
    """The manifest and the real routes list the same methods and paths."""
    routed, _ = walk_routes()
    listed = {(row.method, row.route) for row in ROUTES}
    assert routed - listed == set()
    assert listed - routed == set()
