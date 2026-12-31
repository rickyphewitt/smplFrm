"""The list of every route smplFrm answers, with the access level each one needs.

This is the one place that says who may call what. Nothing reads it while a
request is handled yet: no route is denied because of it. The access tests
compare it with the real URL configuration and report where the two differ, so
a route that nobody classified shows up in the test report.

Access levels (the `scope` of a row):

- anonymous: anyone, with no login and no frame cookie.
- display: an approved frame (a browser showing photos), or an administrator.
- user: any logged-in user, for that user's own records only.
- admin: a logged-in user who holds the administrator role.

`own` is set on a `display` row that only lets a frame read its own record
(for example its own config). The administrator may read any.

`frame_may_send` is set on a row that is `admin` for everything except one kind
of request body that a frame still has to make. The frame page asks the server
to preload its photo cache by posting a task of that type, so a rule that only
read the row would stop frames from preloading. The rows that carry it are
listed by the access checks so that whoever enforces access has to handle them.

`setup_grant_may_call` is set on a row that a caller with no login may still
make, as long as that caller holds the setup grant. First-run setup makes the
first account and sets its password before anyone can log in, so a rule that
only read the row's access level would refuse both calls and nobody could ever
set up. The grant is a cookie that the setup code buys; it is not a login and it
opens only those two calls, and only while no administrator can log in. The
rows that carry it are listed by the access checks so that whoever enforces
access has to handle them.

This file is the access manifest. It is not the API contract manifest named in
the API standards, which classifies routes by response format.

A method is listed when the URL configuration hands it to a handler. A method
that is not listed (for example DELETE on a read-only list) gets the same
access level as the route it belongs to. HEAD and OPTIONS follow GET, so they
are not listed.

Routes are written the way a person calls them, with `{id}` standing for the
public id of one record. The `.json` style format suffix that the router also
accepts for every API route (`/api/v1/images.json`) is the same route and the
same access level, so it is not listed.
"""

from typing import NamedTuple

ANONYMOUS = "anonymous"
DISPLAY = "display"
USER = "user"
ADMIN = "admin"

SCOPES = (ANONYMOUS, DISPLAY, USER, ADMIN)


class Route(NamedTuple):
    method: str
    route: str
    scope: str
    own: bool = False
    frame_may_send: tuple = ()
    setup_grant_may_call: bool = False


def _rows(
    route, scope, methods, own=False, frame_may_send=(), setup_grant_may_call=False
):
    return [
        Route(method, route, scope, own, frame_may_send, setup_grant_may_call)
        for method in methods.split()
    ]


ROUTES = [
    # Pages and infrastructure.
    *_rows("/", ANONYMOUS, "GET"),
    *_rows("/health", ANONYMOUS, "GET"),
    *_rows("/ready", ANONYMOUS, "GET"),
    # Sessions. Logging in is open to anyone who can pass the CSRF check. Ending
    # or listing sessions needs a login, and only ever shows the caller's own.
    *_rows("/api/v1/login", ANONYMOUS, "POST"),
    *_rows("/api/v1/logout", USER, "POST"),
    *_rows("/api/v1/sessions", USER, "GET"),
    *_rows("/api/v1/sessions/{id}", USER, "DELETE"),
    # First-run setup. Trading the setup code is open to anyone while setup is
    # open (and answers 403 once it is closed). Making the first account is an
    # administrator action that the grant bought with the setup code may also
    # do, while setup is open and nobody else can. Setting a password is a user
    # route that also accepts that grant, for the account the grant made.
    *_rows("/api/v1/setups", ANONYMOUS, "POST"),
    # Users. Only the first account can be made, and only through setup. A user
    # reads their own record; an administrator reads any.
    *_rows("/api/v1/users", ADMIN, "GET"),
    *_rows("/api/v1/users", ADMIN, "POST", setup_grant_may_call=True),
    *_rows("/api/v1/users/{id}", USER, "GET"),
    *_rows("/api/v1/passwords/{id}", USER, "PUT", setup_grant_may_call=True),
    # Roles are fixed in code and only an administrator reads them.
    *_rows("/api/v1/roles", ADMIN, "GET"),
    *_rows("/api/v1/roles/{id}", ADMIN, "GET"),
    # Plugin routes. The Spotify callback is the browser coming back from
    # Spotify and finishes the connection for the whole install.
    *_rows("/api/v1/plugins/spotify/auth", ADMIN, "GET"),
    *_rows("/api/v1/plugins/spotify/callback", ADMIN, "GET"),
    *_rows("/api/v1/plugins/spotify/status", DISPLAY, "GET"),
    *_rows("/api/v1/plugins/weather/current", DISPLAY, "GET"),
    # Photos. The frame page reads them; writing is not supported (405).
    *_rows("/api/v1/images", DISPLAY, "GET"),
    *_rows("/api/v1/images", ADMIN, "POST"),
    *_rows("/api/v1/images/{id}", DISPLAY, "GET"),
    *_rows("/api/v1/images/{id}", ADMIN, "PUT PATCH DELETE"),
    *_rows("/api/v1/images/{id}/display", DISPLAY, "GET"),
    *_rows("/api/v1/images_metadata", DISPLAY, "GET"),
    *_rows("/api/v1/images_metadata", ADMIN, "POST"),
    *_rows("/api/v1/images_metadata/{id}", DISPLAY, "GET"),
    *_rows("/api/v1/images_metadata/{id}", ADMIN, "PUT PATCH DELETE"),
    # Configs. A frame reads the one config it shows; the list is for settings.
    *_rows("/api/v1/configs", ADMIN, "GET POST"),
    *_rows("/api/v1/configs/{id}", DISPLAY, "GET", own=True),
    *_rows("/api/v1/configs/{id}", ADMIN, "PUT PATCH DELETE"),
    # Tasks. Starting a task is an admin action, except that a frame may start
    # the preload of its own photo cache. A row holds one access level, so the
    # exception is carried in `frame_may_send`.
    *_rows("/api/v1/tasks", ADMIN, "GET"),
    *_rows(
        "/api/v1/tasks",
        ADMIN,
        "POST",
        frame_may_send=("preload_image_cache_tasks",),
    ),
    *_rows("/api/v1/tasks/{id}", ADMIN, "GET PUT PATCH DELETE"),
    # Plugin settings hold credentials and the weather location.
    *_rows("/api/v1/plugins", ADMIN, "GET POST"),
    *_rows("/api/v1/plugins/{id}", ADMIN, "GET PUT PATCH DELETE"),
    *_rows("/api/v1/themes", ADMIN, "GET"),
    *_rows("/api/v1/tags", ADMIN, "GET"),
    *_rows("/api/v1/tags/{id}", ADMIN, "GET"),
    # Library filters. A frame reads the one filter its config links.
    *_rows("/api/v1/library_filters", ADMIN, "GET POST"),
    *_rows("/api/v1/library_filters/{id}", DISPLAY, "GET", own=True),
    *_rows("/api/v1/library_filters/{id}", ADMIN, "PUT DELETE"),
    *_rows("/api/v1/library_filter_rules", ADMIN, "GET POST"),
    *_rows("/api/v1/library_filter_rules/{id}", ADMIN, "GET PUT DELETE"),
    *_rows("/api/v1/library_filter_settings", ADMIN, "GET"),
    *_rows("/api/v1/library_filter_settings/{id}", ADMIN, "GET PUT"),
    # Frames. A frame reads its own record and its own state.
    *_rows("/api/v1/frames", ADMIN, "GET"),
    *_rows("/api/v1/frames/{id}", DISPLAY, "GET", own=True),
    *_rows("/api/v1/frames/{id}", ADMIN, "PUT"),
    *_rows("/api/v1/frame_groups", ADMIN, "GET POST"),
    *_rows("/api/v1/frame_groups/{id}", ADMIN, "GET PUT DELETE"),
    *_rows("/api/v1/frame_statuses", ADMIN, "GET"),
    *_rows("/api/v1/frame_statuses/{id}", ADMIN, "GET"),
    *_rows("/api/v1/frame_states", DISPLAY, "GET", own=True),
    *_rows("/api/v1/frame_states/{id}", DISPLAY, "GET", own=True),
]

# Served by the static file middleware, so they are not in the URL
# configuration. CSS, JavaScript, fonts and icons; nothing secret.
SERVED_OUTSIDE_URL_CONF = [
    *_rows("/static/", ANONYMOUS, "GET"),
]
