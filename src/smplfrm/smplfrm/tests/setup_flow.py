"""Helpers that walk first-run setup, for the tests of the routes it touches."""

from smplfrm.services.setup_service import SetupService
from smplfrm.tests.session_client import (
    SessionClient,
    resource_body,
    user_link,
)

SETUPS = "/api/v1/setups"
USERS = "/api/v1/users"
PASSWORDS = "/api/v1/passwords"
SETUP_EMAIL = "owner@example.com"
SETUP_PASSWORD = "a long and unusual passphrase"


def answer(response):
    """The decoded body of a response."""
    return response.json()


def start_setup(client=None, code=None):
    """Step 1: a browser trades the code for the setup cookie. Returns (client, response).

    Makes a code when none is given.
    """
    client = client or SessionClient()
    code = code or SetupService().make_code()
    if "smplfrm_csrf" not in client.cookies:
        client.fetch_csrf_cookie()
    response = client.send(
        "post", SETUPS, resource_body("setups", {"setup_code": code})
    )
    # Kept so a second browser can use the same code, as a second person would.
    client.setup_code = code
    return client, response


def make_first_user(client, username=SETUP_EMAIL):
    """Step 2: the holder of the setup cookie makes the account. Returns the response."""
    return client.send("post", USERS, resource_body("users", {"username": username}))


def set_first_password(client, user_id, password=SETUP_PASSWORD, **extra):
    """Step 3: the holder of the setup cookie sets the password. Returns the response."""
    return client.send(
        "put",
        f"{PASSWORDS}/{user_id}",
        resource_body(
            "passwords",
            {"new_password": password},
            id=user_id,
            relationships=user_link(user_id),
        ),
        **extra,
    )


def finish_setup(client=None, username=SETUP_EMAIL, password=SETUP_PASSWORD):
    """Runs steps 1 to 3. Returns (client, user id). Nobody is logged in."""
    client, response = start_setup(client)
    assert response.status_code == 201, response.content
    response = make_first_user(client, username)
    assert response.status_code == 201, response.content
    user_id = answer(response)["data"]["id"]
    response = set_first_password(client, user_id, password)
    assert response.status_code == 200, response.content
    return client, user_id
