"""The session routes change nothing for routes that existed before them.

A frame reads photos with its cookie and no login. A session cookie sent to an
older route is not looked at, and no older answer gains a cookie.
"""

import pytest
from django.test import Client

from smplfrm.models import FrameState, LoginSession
from smplfrm.services.frame_service import COOKIE_NAME, FrameService
from smplfrm.tests.session_client import JSONAPI

pytestmark = pytest.mark.django_db

SESSION_COOKIES = {"smplfrm_session", "smplfrm_csrf"}


@pytest.fixture
def active_frame_client():
    frame, credential = FrameService().register("Test Browser", "10.0.0.5")
    FrameState.objects.filter(frame=frame).update(state=FrameState.STATE_ACTIVE)
    client = Client()
    client.cookies[COOKIE_NAME] = credential
    return client


def test_a_paired_frame_reads_photos_with_no_login(active_frame_client):
    response = active_frame_client.get("/api/v1/images", HTTP_ACCEPT=JSONAPI)

    assert response.status_code == 200
    assert not SESSION_COOKIES & set(response.cookies)
    assert (
        "Cache-Control" not in response or "no-store" not in response["Cache-Control"]
    )


def test_the_frame_page_sets_the_frame_cookie_and_the_csrf_cookie_only():
    response = Client().get("/")

    assert response.status_code == 200
    assert set(response.cookies) == {COOKIE_NAME, "smplfrm_csrf"}


def test_the_csrf_cookie_of_the_frame_page_is_not_http_only_and_is_reused(
    active_frame_client,
):
    first = active_frame_client.get("/")
    token = first.cookies["smplfrm_csrf"].value
    second = active_frame_client.get("/")

    assert not first.cookies["smplfrm_csrf"]["httponly"]
    assert first.cookies["smplfrm_csrf"]["samesite"] == "Lax"
    # A browser that sends the cookie back keeps the same value.
    assert second.cookies["smplfrm_csrf"].value == token
    assert COOKIE_NAME not in second.cookies


@pytest.mark.parametrize(
    "path", ["/api/v1/themes", "/api/v1/configs", "/api/v1/images", "/health"]
)
def test_a_session_cookie_does_not_change_an_older_answer(path, session_client):
    plain = Client().get(path, HTTP_ACCEPT=JSONAPI)
    row_before = LoginSession.objects.values().get()
    session_client.cookies.pop("smplfrm_csrf", None)

    with_cookie = session_client.get(path, HTTP_ACCEPT=JSONAPI)

    assert with_cookie.status_code == plain.status_code
    assert with_cookie.content == plain.content
    assert not SESSION_COOKIES & set(with_cookie.cookies)
    # The session is not touched by a route that does not use it.
    assert LoginSession.objects.values().get() == row_before


def test_an_older_write_with_no_csrf_token_still_works_as_before(session_client):
    """Older routes do not ask for the CSRF token, with or without a session."""
    response = session_client.post(
        "/api/v1/tasks",
        data="{}",
        content_type=JSONAPI,
        HTTP_ACCEPT=JSONAPI,
    )

    # Whatever it answers, it is not the CSRF refusal of the session routes.
    assert b"csrf_failed" not in response.content
