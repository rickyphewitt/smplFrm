"""How long a session lives, and what a request writes to it.

Time is moved by replacing the clock, so a month passes in a test.
"""

from contextlib import contextmanager
from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone

from smplfrm.models import LoginSession
from smplfrm.tests.session_client import SessionClient

SESSIONS = "/api/v1/sessions"
WEEK = 7 * 24 * 60 * 60

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _fast_password_hashing(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@contextmanager
def at(moment):
    """Runs the block as if the clock showed `moment`."""
    with mock.patch("django.utils.timezone.now", return_value=moment):
        yield


@pytest.fixture
def start():
    """The moment a browser logs in: a fixed point that later steps count from."""
    return timezone.now().replace(microsecond=0)


@pytest.fixture
def browser(email_user, start):
    """A browser that logged in at `start`, from one address with one agent."""
    client = SessionClient()
    with at(start):
        response = client.login(REMOTE_ADDR="10.0.0.1", HTTP_USER_AGENT="First Agent")
    assert response.status_code == 201
    return client


def request_at(browser, moment, **extra):
    with at(moment):
        return browser.send("get", SESSIONS, **extra)


class TestWhatARequestWrites:
    def test_a_new_session_reads_as_never_used(self, browser, start):
        row = LoginSession.objects.get()

        assert row.created == row.last_seen
        assert row.expires_at == row.created + timedelta(days=30)

    def test_a_request_inside_the_minute_writes_nothing(self, browser, start):
        request_at(
            browser,
            start + timedelta(seconds=59),
            REMOTE_ADDR="10.0.0.2",
            HTTP_USER_AGENT="Second Agent",
        )

        row = LoginSession.objects.get()
        assert row.last_seen == start
        assert (row.ip, row.user_agent) == ("10.0.0.1", "First Agent")

    def test_a_request_after_the_minute_refreshes_use_address_and_agent(
        self, browser, start
    ):
        later = start + timedelta(seconds=61)

        request_at(
            browser, later, REMOTE_ADDR="10.0.0.2", HTTP_USER_AGENT="Second Agent"
        )

        row = LoginSession.objects.get()
        assert row.last_seen == later
        assert (row.ip, row.user_agent) == ("10.0.0.2", "Second Agent")

    def test_the_agent_is_cut_to_255_characters(self, browser, start):
        request_at(
            browser,
            start + timedelta(minutes=2),
            HTTP_USER_AGENT="a" * 400,
        )

        assert len(LoginSession.objects.get().user_agent) == 255

    def test_the_end_of_the_session_is_never_moved_by_use(self, browser, start):
        request_at(browser, start + timedelta(days=3))

        assert LoginSession.objects.get().expires_at == start + timedelta(days=30)


class TestTheCookie:
    def test_is_sent_once_at_login_and_lasts_until_the_session_ends(
        self, email_user, start
    ):
        client = SessionClient()

        with at(start):
            response = client.login()

        assert response.cookies["smplfrm_session"]["max-age"] == 30 * 24 * 60 * 60

    @pytest.mark.parametrize("days", [1, 2, 8, 20, 29])
    def test_is_not_sent_again_while_the_session_is_used(self, browser, start, days):
        for day in range(1, days + 1):
            response = request_at(browser, start + timedelta(days=day))

            assert "smplfrm_session" not in response.cookies


class TestEndOfASession:
    def test_ends_after_seven_days_unused(self, browser, start):
        assert (
            request_at(browser, start + timedelta(days=7, seconds=-1)).status_code
            == 200
        )

    def test_a_week_and_a_second_unused_is_over(self, browser, start):
        response = request_at(browser, start + timedelta(days=7, seconds=1))

        assert response.status_code == 401

    def test_use_extends_the_idle_time(self, browser, start):
        request_at(browser, start + timedelta(days=6))

        response = request_at(browser, start + timedelta(days=12))

        assert response.status_code == 200

    def test_a_session_used_every_day_still_ends_30_days_after_login(
        self, browser, start
    ):
        for day in range(1, 30):
            assert (
                request_at(browser, start + timedelta(days=day)).status_code == 200
            ), day

        assert (
            request_at(browser, start + timedelta(days=30, seconds=1)).status_code
            == 401
        )

    def test_use_on_day_29_does_not_move_the_stop(self, browser, start):
        for day in (6, 12, 18, 24, 29):
            assert request_at(browser, start + timedelta(days=day)).status_code == 200

        response = request_at(browser, start + timedelta(days=30, seconds=1))

        assert response.status_code == 401
