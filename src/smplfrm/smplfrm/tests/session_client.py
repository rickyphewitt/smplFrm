"""A browser-like test client for the session routes, and its shared constants."""

import json

from django.test import Client

SESSION_USERNAME = "owner@example.com"
SESSION_PASSWORD = "correct horse battery staple"
JSONAPI = "application/vnd.api+json"


class SessionClient(Client):
    """A browser-like client: it enforces CSRF checks, as a real browser is held to.

    Django's and DRF's test clients skip the CSRF check unless asked, which
    would hide the very rule these routes exist to enforce.
    """

    def __init__(self, **defaults):
        super().__init__(enforce_csrf_checks=True, **defaults)

    @property
    def csrf_token(self):
        return self.cookies["smplfrm_csrf"].value

    @property
    def session_cookie(self):
        morsel = self.cookies.get("smplfrm_session")
        return morsel.value if morsel else None

    def fetch_csrf_cookie(self):
        """Gets the CSRF cookie the way a script does: from a 401 of the probe."""
        return self.get("/api/v1/sessions", HTTP_ACCEPT=JSONAPI)

    def send(self, method, path, body=None, token="from-cookie", **extra):
        """Sends a JSON:API request with the CSRF header a browser would add.

        `token` is the header value; "from-cookie" copies the cookie and None
        leaves the header out.
        """
        extra.setdefault("HTTP_ACCEPT", JSONAPI)
        if token == "from-cookie":
            token = self.csrf_token if "smplfrm_csrf" in self.cookies else None
        if token is not None:
            extra["HTTP_X_CSRFTOKEN"] = token
        if body is not None:
            extra["data"] = json.dumps(body)
            extra["content_type"] = JSONAPI
        elif method != "get":
            # Django's client would otherwise send an empty multipart form.
            extra["data"] = ""
            extra["content_type"] = JSONAPI
        return getattr(self, method)(path, **extra)

    def login(self, username=SESSION_USERNAME, password=SESSION_PASSWORD, **extra):
        if "smplfrm_csrf" not in self.cookies:
            self.fetch_csrf_cookie()
        return self.send(
            "post", "/api/v1/login", login_body(username, password), **extra
        )


def login_body(username=SESSION_USERNAME, password=SESSION_PASSWORD):
    return {
        "data": {
            "type": "sessions",
            "attributes": {"username": username, "password": password},
        }
    }


def resource_body(resource_type, attributes=None, id=None, relationships=None):
    """A JSON:API request document for one resource."""
    data = {"type": resource_type}
    if id is not None:
        data["id"] = id
    if attributes is not None:
        data["attributes"] = attributes
    if relationships is not None:
        data["relationships"] = relationships
    return {"data": data}


def user_link(user_id):
    """A to-one `user` relationship naming a user."""
    return {"user": {"data": {"type": "users", "id": user_id}}}
