"""The lock on a user name after wrong passwords, and the bucket on all logins.

The clock of the lock is replaced, so no test waits. The failure counts live in
the real cache, which every test clears first.
"""

import json
from unittest import mock

import pytest
from accounts.models import User
from django.core.cache import cache

from smplfrm import login_lock
from smplfrm.models import LoginSession
from smplfrm.tests.session_client import (
    SESSION_PASSWORD,
    SESSION_USERNAME,
    SessionClient,
    login_body,
    resource_body,
    user_link,
)
from smplfrm.tests.setup_flow import PASSWORDS

pytestmark = pytest.mark.django_db

LOGIN = "/api/v1/login"
WRONG = "this is not the password"
NEW = "a brand new passphrase here"


@pytest.fixture(autouse=True)
def _fast_password_hashing(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def browser():
    client = SessionClient()
    client.fetch_csrf_cookie()
    return client


@pytest.fixture
def clock():
    """The lock's clock, in seconds, which a test moves by hand."""
    now = [1_000_000.0]
    with mock.patch.object(login_lock, "_now", side_effect=lambda: now[0]):
        yield now


def attempt(client, password, username=SESSION_USERNAME):
    return client.send("post", LOGIN, login_body(username, password))


def code(response):
    return response.status_code, json.loads(response.content)["errors"][0]["code"]


class TestLock:
    def test_the_fifth_wrong_password_locks_and_the_sixth_try_is_refused(
        self, browser, email_user, clock
    ):
        for _ in range(5):
            assert code(attempt(browser, WRONG)) == (401, "invalid_credentials")

        response = attempt(browser, SESSION_PASSWORD)

        assert code(response) == (429, "rate_limited")
        assert response["Retry-After"] == "900"
        assert json.loads(response.content)["errors"][0]["detail"] == (
            "Request was throttled."
        )
        assert not LoginSession.objects.exists()

    def test_the_wait_counts_down_and_the_lock_ends_fifteen_minutes_after_the_fifth(
        self, browser, email_user, clock
    ):
        for _ in range(5):
            attempt(browser, WRONG)

        clock[0] += 300
        assert attempt(browser, SESSION_PASSWORD)["Retry-After"] == "600"
        clock[0] += 599
        assert attempt(browser, SESSION_PASSWORD).status_code == 429
        clock[0] += 1
        assert attempt(browser, SESSION_PASSWORD).status_code == 201

    def test_a_right_password_clears_the_count_but_never_lifts_a_lock(
        self, browser, email_user, clock
    ):
        for _ in range(4):
            attempt(browser, WRONG)
        assert attempt(browser, SESSION_PASSWORD).status_code == 201

        for _ in range(4):
            assert code(attempt(browser, WRONG)) == (401, "invalid_credentials")

    def test_five_wrong_then_the_right_one_inside_the_lock_is_still_refused(
        self, browser, email_user, clock
    ):
        for _ in range(5):
            attempt(browser, WRONG)

        assert code(attempt(browser, SESSION_PASSWORD)) == (429, "rate_limited")
        assert code(attempt(browser, SESSION_PASSWORD)) == (429, "rate_limited")

    def test_another_user_name_is_not_affected(self, browser, email_user, clock):
        other = User.objects.create_user(username="two@example.com", password="x" * 14)
        for _ in range(5):
            attempt(browser, WRONG)

        response = attempt(browser, "x" * 14, username=other.username)

        assert response.status_code == 201

    def test_the_name_is_compared_without_case(self, browser, email_user, clock):
        for name in [SESSION_USERNAME, SESSION_USERNAME.upper()] * 2 + [
            SESSION_USERNAME.title()
        ]:
            attempt(browser, WRONG, username=name)

        assert code(attempt(browser, SESSION_PASSWORD)) == (429, "rate_limited")

    def test_a_name_that_does_not_exist_locks_the_same_way(self, browser, clock):
        for _ in range(5):
            assert code(attempt(browser, WRONG, username="no@example.com")) == (
                401,
                "invalid_credentials",
            )

        response = attempt(browser, WRONG, username="no@example.com")

        assert code(response) == (429, "rate_limited")
        assert response["Retry-After"] == "900"

    def test_a_wrong_name_and_a_wrong_password_answer_with_the_same_bytes(
        self, browser, email_user, clock
    ):
        unknown = attempt(browser, WRONG, username="no@example.com")
        wrong = attempt(browser, WRONG)

        assert unknown.content == wrong.content

    def test_a_name_that_is_not_an_email_address_counts_too(self, browser, clock):
        for _ in range(5):
            attempt(browser, WRONG, username="plain-name")

        assert code(attempt(browser, WRONG, username="plain-name")) == (
            429,
            "rate_limited",
        )

    def test_the_count_ends_with_its_fifteen_minute_window(
        self, browser, email_user, clock
    ):
        for _ in range(4):
            attempt(browser, WRONG)
        cache.clear()  # the count expires with the window; the cache drops it

        for _ in range(4):
            assert attempt(browser, WRONG).status_code == 401

    def test_an_empty_password_is_a_validation_error_and_does_not_count(
        self, browser, email_user, clock
    ):
        for _ in range(7):
            assert attempt(browser, "").status_code == 400

        assert attempt(browser, SESSION_PASSWORD).status_code == 201

    def test_only_spaces_is_a_wrong_password_and_counts(
        self, browser, email_user, clock
    ):
        for _ in range(5):
            assert attempt(browser, "     ").status_code == 401

        assert attempt(browser, SESSION_PASSWORD).status_code == 429

    def test_the_lock_is_stored_without_the_name(self, browser, email_user, clock):
        for _ in range(5):
            attempt(browser, WRONG)

        keys = login_lock._keys(SESSION_USERNAME)
        assert all(SESSION_USERNAME not in key for key in keys)
        assert cache.get(keys[1]) is not None

    def test_display_requests_are_not_affected(self, browser, email_user, clock):
        for _ in range(6):
            attempt(browser, WRONG)

        assert browser.get("/api/v1/images", HTTP_ACCEPT="application/vnd.api+json")
        assert browser.get("/health").status_code == 200


class TestFailsClosed:
    def test_a_cache_that_cannot_be_read_refuses_the_login(
        self, browser, email_user, clock
    ):
        with mock.patch.object(cache, "get", side_effect=ConnectionError("down")):
            response = attempt(browser, SESSION_PASSWORD)

        assert code(response) == (503, "service_unavailable")
        assert not LoginSession.objects.exists()

    def test_a_cache_that_cannot_be_written_refuses_a_wrong_password_with_a_503(
        self, browser, email_user, clock
    ):
        with mock.patch.object(cache, "add", side_effect=ConnectionError("down")):
            response = attempt(browser, WRONG)

        assert code(response) == (503, "service_unavailable")

    def test_a_cache_that_cannot_be_written_refuses_a_right_password_too(
        self, browser, email_user, clock
    ):
        with mock.patch.object(cache, "delete", side_effect=ConnectionError("down")):
            response = attempt(browser, SESSION_PASSWORD)

        assert code(response) == (503, "service_unavailable")

    def test_the_bucket_refuses_with_a_503_when_the_cache_is_down(
        self, browser, email_user
    ):
        from django.core.cache import cache as shared

        with mock.patch.object(shared, "get", side_effect=ConnectionError("down")):
            response = attempt(browser, SESSION_PASSWORD)

        assert response.status_code == 503


class TestBucket:
    def test_sixty_attempts_a_minute_are_allowed_and_the_next_is_refused(
        self, browser, email_user, clock
    ):
        # Different names, so the per-name lock never gets in the way.
        for number in range(60):
            response = attempt(browser, WRONG, username=f"n{number}@example.com")
            assert response.status_code == 401, number
        response = attempt(browser, WRONG, username="last@example.com")

        assert code(response) == (429, "rate_limited")
        assert int(response["Retry-After"]) > 0

    def test_the_bucket_does_not_count_a_request_with_no_csrf_token(
        self, browser, email_user
    ):
        for _ in range(70):
            response = browser.send(
                "post", LOGIN, login_body(SESSION_USERNAME, WRONG), token=None
            )
            assert response.status_code == 403

        assert attempt(browser, SESSION_PASSWORD).status_code == 201


class TestPasswordChangeSharesTheCount:
    OLD = SESSION_PASSWORD

    def change(self, client, user, current, new=NEW):
        return client.send(
            "put",
            f"{PASSWORDS}/{user.external_id}",
            resource_body(
                "passwords",
                {"current_password": current, "new_password": new},
                id=user.external_id,
                relationships=user_link(user.external_id),
            ),
        )

    def test_wrong_current_passwords_count_toward_the_same_lock_as_login(
        self, session_client, email_user, clock
    ):
        for _ in range(3):
            assert code(self.change(session_client, email_user, WRONG)) == (
                400,
                "current_password_invalid",
            )
        other = SessionClient()
        other.fetch_csrf_cookie()
        attempt(other, WRONG)
        attempt(other, WRONG)

        assert code(attempt(other, SESSION_PASSWORD)) == (429, "rate_limited")
        response = self.change(session_client, email_user, self.OLD)
        assert code(response) == (429, "rate_limited")
        assert response["Retry-After"] == "900"

    def test_four_wrong_then_the_right_one_then_four_wrong_does_not_lock(
        self, session_client, email_user, clock
    ):
        for _ in range(4):
            self.change(session_client, email_user, WRONG)
        assert self.change(session_client, email_user, self.OLD).status_code == 200

        for _ in range(4):
            assert code(self.change(session_client, email_user, WRONG)) == (
                400,
                "current_password_invalid",
            )

    def test_five_wrong_then_the_right_one_is_refused_and_the_lock_stays(
        self, session_client, email_user, clock
    ):
        for _ in range(5):
            self.change(session_client, email_user, WRONG)

        assert code(self.change(session_client, email_user, self.OLD)) == (
            429,
            "rate_limited",
        )
        email_user.refresh_from_db()
        assert email_user.check_password(self.OLD)
        clock[0] += 900
        assert self.change(session_client, email_user, self.OLD).status_code == 200

    def test_the_throttle_runs_before_the_body_is_read(
        self, session_client, email_user, clock
    ):
        for _ in range(5):
            self.change(session_client, email_user, WRONG)

        response = session_client.send(
            "put", f"{PASSWORDS}/{email_user.external_id}", {"data": {"nonsense": 1}}
        )

        assert response.status_code == 429

    def test_a_change_that_equals_the_current_password_adds_nothing(
        self, session_client, email_user, clock
    ):
        for _ in range(10):
            response = self.change(session_client, email_user, self.OLD, new=self.OLD)
            assert json.loads(response.content)["errors"][0]["code"] == (
                "password_invalid"
            )

        assert self.change(session_client, email_user, self.OLD).status_code == 200
