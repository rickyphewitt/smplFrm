"""Passwords: set the first password (setup step 3) and change your own.

The routes are held to the rules a browser is: the CSRF token is enforced.
"""

import json
from datetime import timedelta
from unittest import mock

import pytest
from accounts.models import User
from django.core import signing
from django.db import DatabaseError
from django.utils import timezone

from smplfrm.models import FrameState, LoginSession, SetupCode
from smplfrm.services.frame_service import COOKIE_NAME, FrameService
from smplfrm.services.setup_service import SETUP_MAX_CALLS, SetupService
from smplfrm.services.user_service import UserService
from smplfrm.tests.session_client import (
    SessionClient,
    login_body,
    resource_body,
    user_link,
)
from smplfrm.tests.setup_flow import (
    PASSWORDS,
    SETUP_EMAIL,
    SETUP_PASSWORD,
    answer,
    finish_setup,
    make_first_user,
    set_first_password,
    start_setup,
)

pytestmark = pytest.mark.django_db

FIXED = (
    "This password is not allowed. Use 12 to 256 characters and avoid common "
    "or numeric passwords."
)
SAME = "The new password must differ from the current one."
OLD = "the old passphrase is long"
NEW = "a brand new passphrase here"


@pytest.fixture(autouse=True)
def _fast_password_hashing(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


def error(response):
    errors = json.loads(response.content)["errors"]
    assert len(errors) == 1
    return response.status_code, errors[0]["code"], errors[0]["detail"]


def pointer(response):
    return json.loads(response.content)["errors"][0].get("source", {}).get("pointer")


def change_body(user_id, current=OLD, new=NEW, **members):
    attributes = {"current_password": current, "new_password": new}
    attributes.update(members)
    return resource_body(
        "passwords", attributes, id=user_id, relationships=user_link(user_id)
    )


def change(client, user_id, current=OLD, new=NEW, **extra):
    return client.send(
        "put", f"{PASSWORDS}/{user_id}", change_body(user_id, current, new), **extra
    )


@pytest.fixture
def owner():
    """An administrator who can log in, with a known password."""
    user = User.objects.create_user(username="boss@example.com", password=OLD)
    user.groups.add(UserService.admin_group())
    return user


@pytest.fixture
def browser(owner):
    """A browser logged in as the owner."""
    client = SessionClient()
    response = client.login(owner.username, OLD)
    assert response.status_code == 201, response.content
    return client


@pytest.fixture
def granted():
    """A browser that holds the setup cookie and has made the first account."""
    client, response = start_setup()
    assert response.status_code == 201
    user_id = answer(make_first_user(client))["data"]["id"]
    return client, user_id


class TestSetTheFirstPassword:
    def test_it_sets_the_password_closes_setup_and_logs_nobody_in(self, granted):
        client, user_id = granted

        response = set_first_password(client, user_id)

        assert response.status_code == 200
        assert json.loads(response.content) == {
            "data": {
                "type": "passwords",
                "id": user_id,
                "relationships": {"user": {"data": {"type": "users", "id": user_id}}},
            }
        }
        user = User.objects.get()
        assert user.check_password(SETUP_PASSWORD)
        assert user.password.startswith("md5$")  # the test hasher, see the fixture
        assert UserService.admin_exists()
        assert not SetupCode.objects.exists()
        assert "smplfrm_session" not in response.cookies
        assert not LoginSession.objects.exists()
        assert response["Cache-Control"] == "no-store"

    def test_the_setup_cookie_is_cleared(self, granted):
        client, user_id = granted

        response = set_first_password(client, user_id)

        assert response.cookies["smplfrm_setup"]["max-age"] == 0
        assert response.cookies["smplfrm_setup"].value == ""

    def test_after_step_three_the_new_password_logs_in_and_the_old_code_is_closed(
        self, granted
    ):
        client, user_id = granted
        set_first_password(client, user_id)

        login = client.send(
            "post", "/api/v1/login", login_body(SETUP_EMAIL, SETUP_PASSWORD)
        )
        again = client.send(
            "post",
            "/api/v1/setups",
            resource_body("setups", {"setup_code": SetupService().make_code()}),
        )

        assert login.status_code == 201
        assert error(again)[:2] == (403, "forbidden")

    def test_the_real_hasher_stores_pbkdf2(self, granted, settings):
        settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.PBKDF2PasswordHasher"]
        client, user_id = granted

        set_first_password(client, user_id)

        assert User.objects.get().password.startswith("pbkdf2_sha256$")

    def test_current_password_is_not_accepted_under_the_setup_cookie(self, granted):
        client, user_id = granted

        response = client.send("put", f"{PASSWORDS}/{user_id}", change_body(user_id))

        assert response.status_code == 400
        assert pointer(response) == "/data/attributes/current_password"
        assert not User.objects.get().has_usable_password()

    def test_a_password_with_spaces_at_the_ends_is_trimmed(self, granted):
        client, user_id = granted

        set_first_password(client, user_id, f"  {SETUP_PASSWORD}  ")

        assert User.objects.get().check_password(SETUP_PASSWORD)

    def test_the_length_counts_the_trimmed_password(self, granted):
        client, user_id = granted

        response = set_first_password(client, user_id, " " + "a1b2c3d4e5f" + " ")

        assert error(response)[1] == "password_invalid"

    def test_the_setup_allows_ten_calls_and_the_eleventh_is_refused(self, granted):
        client, user_id = granted
        # One call was spent making the account.
        for _ in range(SETUP_MAX_CALLS - 1):
            assert error(set_first_password(client, user_id, "short"))[1] == (
                "password_invalid"
            )

        response = set_first_password(client, user_id)

        assert error(response)[:2] == (429, "rate_limited")
        assert not User.objects.get().has_usable_password()

    def test_a_failure_while_writing_leaves_setup_open(self, granted):
        client, user_id = granted
        with mock.patch.object(SetupService, "finish", side_effect=DatabaseError):
            response = set_first_password(client, user_id)

        assert response.status_code == 503
        assert not User.objects.get().has_usable_password()
        assert SetupCode.objects.exists()


class TestSetupPasswordRules:
    @pytest.mark.parametrize(
        "password",
        [
            "short1!",
            "elevenchar1",
            "password1234",
            "1234567890123",
            "owner@example.com",
            "x" * 257,
            "     ",
            "",
        ],
    )
    def test_each_broken_rule_gives_the_one_fixed_answer(self, granted, password):
        client, user_id = granted

        response = set_first_password(client, user_id, password)

        assert error(response) == (400, "password_invalid", FIXED)
        assert pointer(response) == "/data/attributes/new_password"
        assert not User.objects.get().has_usable_password()

    def test_a_password_that_breaks_two_rules_gives_one_error(self, granted):
        client, user_id = granted

        response = set_first_password(client, user_id, "123")

        assert len(json.loads(response.content)["errors"]) == 1

    def test_256_characters_are_allowed(self, granted):
        client, user_id = granted

        response = set_first_password(client, user_id, "aB3$" * 64)

        assert response.status_code == 200

    def test_the_answer_never_holds_the_password(self, granted):
        client, user_id = granted

        response = set_first_password(client, user_id, "123")

        assert "123" not in response.content.decode().replace(user_id, "")


class TestWhoIsAllowed:
    def test_no_grant_and_no_session_is_a_401_that_says_setup_is_needed(self):
        client = SessionClient()
        client.fetch_csrf_cookie()

        response = set_first_password(client, "Abcdefgh12345678")

        assert error(response)[:2] == (401, "setup_required")

    def test_no_grant_and_no_session_is_a_401_that_says_to_log_in_once_an_admin_exists(
        self, owner
    ):
        client = SessionClient()
        client.fetch_csrf_cookie()

        response = set_first_password(client, owner.external_id)

        assert error(response)[:2] == (401, "authentication_required")
        assert response["WWW-Authenticate"] == 'Session realm="smplfrm"'

    def test_the_401_comes_before_the_csrf_check(self):
        client = SessionClient()
        client.fetch_csrf_cookie()

        response = set_first_password(client, "Abcdefgh12345678", token=None)

        assert response.status_code == 401

    def test_with_the_setup_cookie_the_csrf_check_is_enforced(self, granted):
        client, user_id = granted

        response = set_first_password(client, user_id, token=None)

        assert error(response)[:2] == (403, "csrf_failed")

    def test_a_cookie_of_a_closed_setup_is_forbidden(self, granted, owner):
        client, user_id = granted

        response = set_first_password(client, user_id)

        assert error(response) == (403, "forbidden", "Access denied")

    def test_a_cookie_of_a_setup_that_a_start_replaced_is_forbidden(self, granted):
        client, user_id = granted
        SetupService().make_code()

        response = set_first_password(client, user_id)

        assert error(response) == (403, "forbidden", "Access denied")

    def test_a_cookie_of_a_finished_setup_is_forbidden(self, granted):
        client, user_id = granted
        value = client.cookies["smplfrm_setup"].value
        assert set_first_password(client, user_id).status_code == 200
        # Setup is over and the row is gone. The answer drops the cookie, so a
        # browser that kept the old value stands in for a second one.
        assert not SetupCode.objects.exists()
        client.cookies["smplfrm_setup"] = value

        response = set_first_password(client, user_id)

        assert error(response)[:2] == (403, "forbidden")

    def test_no_cookie_and_no_session_is_unauthorized_before_and_after_setup(
        self, owner
    ):
        client = SessionClient()
        client.fetch_csrf_cookie()
        assert error(set_first_password(client, owner.external_id))[:2] == (
            401,
            "authentication_required",
        )
        User.objects.all().delete()
        assert error(set_first_password(client, "Abcdefgh12345678"))[:2] == (
            401,
            "setup_required",
        )

    def test_an_unsigned_cookie_is_unauthorized(self, granted):
        client, user_id = granted
        assert set_first_password(client, user_id).status_code == 200
        client.cookies["smplfrm_setup"] = "Abcdefgh12345678"

        response = set_first_password(client, user_id)

        assert error(response)[:2] == (401, "authentication_required")

    def test_an_altered_cookie_is_unauthorized(self, granted):
        client, user_id = granted
        value = client.cookies["smplfrm_setup"].value
        assert set_first_password(client, user_id).status_code == 200
        client.cookies["smplfrm_setup"] = "Abcdefgh12345678" + value[16:]

        response = set_first_password(client, user_id)

        assert error(response)[:2] == (401, "authentication_required")

    def test_a_cookie_of_another_key_is_unauthorized(self, granted):
        client, user_id = granted
        setup = SetupCode.objects.get()
        assert set_first_password(client, user_id).status_code == 200
        client.cookies["smplfrm_setup"] = signing.TimestampSigner(
            key="not the key", salt="smplfrm.setup"
        ).sign(setup.external_id)

        response = set_first_password(client, user_id)

        assert error(response)[:2] == (401, "authentication_required")

    def test_an_old_cookie_of_a_finished_setup_is_unauthorized(self, granted):
        client, user_id = granted
        assert set_first_password(client, user_id).status_code == 200

        later = timezone.now() + timedelta(minutes=31)
        with mock.patch("time.time", return_value=later.timestamp()):
            response = set_first_password(client, user_id)

        assert error(response)[:2] == (401, "authentication_required")

    def test_an_id_that_is_not_the_setups_user_is_forbidden(self, granted):
        client, user_id = granted

        response = set_first_password(client, "Abcdefgh12345678")

        assert error(response) == (403, "forbidden", "Access denied")

    def test_a_setup_with_no_user_yet_is_forbidden(self):
        client, _ = start_setup()

        response = set_first_password(client, "Abcdefgh12345678")

        assert error(response)[:2] == (403, "forbidden")

    def test_the_browser_that_sets_a_password_first_wins_and_the_other_is_refused(
        self, granted
    ):
        client_a, id_a = granted
        client_b, response = start_setup(code=client_a.setup_code)
        assert response.status_code == 201

        assert set_first_password(client_a, id_a).status_code == 200

        # Setup is over, so the other browser is refused.
        response_b = set_first_password(client_b, id_a)
        assert error(response_b) == (403, "forbidden", "Access denied")
        assert User.objects.get().external_id == id_a

    def test_the_setup_of_a_replaced_account_is_forbidden(self, granted):
        client_a, id_a = granted
        client_b, response = start_setup(code=client_a.setup_code)
        assert response.status_code == 201
        id_b = answer(make_first_user(client_b))["data"]["id"]

        # Browser B replaced the account that browser A made.
        response_a = set_first_password(client_a, id_a)
        response_b = set_first_password(client_b, id_b)

        assert error(response_a)[:2] == (403, "forbidden")
        assert response_b.status_code == 200
        assert User.objects.get().external_id == id_b

    def test_the_setup_cookie_cannot_change_the_password_of_a_user_who_can_log_in(
        self, granted, owner
    ):
        client, user_id = granted

        response = set_first_password(client, owner.external_id)

        assert error(response)[1] in {"forbidden", "authentication_required"}
        assert owner.check_password(OLD)

    def test_a_session_of_another_user_is_forbidden(self, browser):
        other = User.objects.create_user(username="two@example.com", password=OLD)

        response = change(browser, other.external_id)

        assert error(response) == (403, "forbidden", "Access denied")
        other.refresh_from_db()
        assert other.check_password(OLD)

    def test_an_unknown_id_is_forbidden(self, browser):
        assert error(change(browser, "NoSuchUser123456"))[:2] == (403, "forbidden")

    @pytest.mark.parametrize("method", ["get", "post", "patch", "delete"])
    def test_only_put_is_allowed(self, browser, owner, method):
        response = browser.send(method, f"{PASSWORDS}/{owner.external_id}")

        assert error(response)[:2] == (405, "method_not_allowed")

    def test_the_collection_does_not_exist(self, browser):
        assert browser.send("put", PASSWORDS).status_code == 404


class TestFrameAtTheLastStep:
    """The browser that finishes setup may hold a frame waiting for approval."""

    def run(self, frame_cookie=None):
        client, response = start_setup()
        assert response.status_code == 201
        user_id = answer(make_first_user(client))["data"]["id"]
        if frame_cookie:
            client.cookies[COOKIE_NAME] = frame_cookie
        return client, set_first_password(client, user_id)

    def state_of(self, frame):
        return FrameState.objects.filter(frame=frame).order_by("-created", "-pk")[0]

    def test_a_pending_frame_becomes_active_and_can_read_photos(self):
        frame, credential = FrameService().register("Browser", "10.0.0.1")

        client, response = self.run(credential)

        assert response.status_code == 200
        state = self.state_of(frame)
        assert state.state == FrameState.STATE_ACTIVE
        assert state.approved_at is not None
        assert FrameState.objects.filter(frame=frame).count() == 2
        photos = client.get("/api/v1/images", HTTP_ACCEPT="application/vnd.api+json")
        assert photos.status_code == 200

    def test_a_blocked_frame_stays_blocked_and_the_step_still_works(self):
        frame, credential = FrameService().register("Browser", "10.0.0.1")
        FrameState.objects.create(frame=frame, state=FrameState.STATE_BLOCKED)

        _, response = self.run(credential)

        assert response.status_code == 200
        assert self.state_of(frame).state == FrameState.STATE_BLOCKED
        assert User.objects.get().has_usable_password()

    def test_a_cookie_that_names_no_frame_changes_nothing(self):
        frame, _ = FrameService().register("Browser", "10.0.0.1")

        _, response = self.run("not-a-credential-of-any-frame")

        assert response.status_code == 200
        assert self.state_of(frame).state == FrameState.STATE_PENDING

    def test_no_cookie_changes_nothing(self):
        frame, _ = FrameService().register("Browser", "10.0.0.1")

        _, response = self.run()

        assert response.status_code == 200
        assert self.state_of(frame).state == FrameState.STATE_PENDING

    def test_a_frame_that_is_already_active_gets_no_second_row(self):
        frame, credential = FrameService().register("Browser", "10.0.0.1")
        FrameService().approve(frame)

        self.run(credential)

        assert FrameState.objects.filter(frame=frame).count() == 2

    def test_the_next_request_with_that_cookie_does_not_read_a_pending_copy(
        self, django_capture_on_commit_callbacks
    ):
        from django.core.cache import cache

        frame, credential = FrameService().register("Browser", "10.0.0.1")
        # The frame is cached as pending by an earlier request.
        assert FrameService().from_credential(credential).current_state.state == (
            FrameState.STATE_PENDING
        )
        client, response = None, None
        with django_capture_on_commit_callbacks(execute=True):
            client, response = self.run(credential)

        assert response.status_code == 200
        cached = FrameService().from_credential(credential)
        assert cached.current_state.state == FrameState.STATE_ACTIVE
        assert cache is not None

    def test_a_failure_leaves_the_frame_pending(self):
        frame, credential = FrameService().register("Browser", "10.0.0.1")
        client, response = start_setup()
        user_id = answer(make_first_user(client))["data"]["id"]
        client.cookies[COOKIE_NAME] = credential

        with mock.patch.object(SetupService, "finish", side_effect=DatabaseError):
            response = set_first_password(client, user_id)

        assert response.status_code == 503
        assert self.state_of(frame).state == FrameState.STATE_PENDING


class TestChangeYourPassword:
    def test_a_right_change_answers_with_no_attributes(self, browser, owner):
        response = change(browser, owner.external_id)

        assert response.status_code == 200
        assert json.loads(response.content) == {
            "data": {
                "type": "passwords",
                "id": owner.external_id,
                "relationships": {
                    "user": {"data": {"type": "users", "id": owner.external_id}}
                },
            }
        }
        assert response["Cache-Control"] == "no-store"

    def test_the_new_password_logs_in_and_the_old_one_does_not(self, browser, owner):
        change(browser, owner.external_id)

        fresh = SessionClient()
        assert fresh.login(owner.username, NEW).status_code == 201
        assert error(SessionClient().login(owner.username, OLD))[1] == (
            "invalid_credentials"
        )

    def test_the_other_sessions_end_and_the_callers_row_stays(self, browser, owner):
        other = SessionClient()
        other.login(owner.username, OLD)
        before = LoginSession.objects.get(
            token_hash=_hash(browser.session_cookie)
        ).external_id

        change(browser, owner.external_id)

        rows = LoginSession.objects.filter(user=owner)
        assert [row.external_id for row in rows] == [before]
        listed = other.get("/api/v1/sessions", HTTP_ACCEPT="application/vnd.api+json")
        assert listed.status_code == 401

    def test_the_old_cookie_stops_working_and_the_new_one_works(self, browser, owner):
        old_cookie = browser.session_cookie
        old_token = browser.csrf_token

        response = change(browser, owner.external_id)

        new_cookie = response.cookies["smplfrm_session"].value
        assert new_cookie and new_cookie != old_cookie
        copy = SessionClient()
        copy.cookies["smplfrm_session"] = old_cookie
        assert (
            copy.get(
                "/api/v1/sessions", HTTP_ACCEPT="application/vnd.api+json"
            ).status_code
            == 401
        )
        browser_after = browser.get(
            "/api/v1/sessions", HTTP_ACCEPT="application/vnd.api+json"
        )
        assert browser_after.status_code == 200
        assert response.cookies["smplfrm_csrf"].value != old_token

    def test_the_same_row_is_listed_with_the_same_id(self, browser, owner):
        listed = json.loads(
            browser.get(
                "/api/v1/sessions", HTTP_ACCEPT="application/vnd.api+json"
            ).content
        )["data"]

        change(browser, owner.external_id)

        after = json.loads(
            browser.get(
                "/api/v1/sessions", HTTP_ACCEPT="application/vnd.api+json"
            ).content
        )["data"]
        assert [row["id"] for row in after] == [row["id"] for row in listed]

    def test_the_cookie_lives_until_the_session_ends(self, browser, owner):
        row = LoginSession.objects.get()

        response = change(browser, owner.external_id)

        left = int((row.expires_at - timezone.now()).total_seconds())
        assert abs(response.cookies["smplfrm_session"]["max-age"] - left) <= 3
        assert response.cookies["smplfrm_session"]["httponly"]

    def test_a_failure_while_ending_other_sessions_keeps_the_old_password(
        self, browser, owner
    ):
        with mock.patch(
            "smplfrm.services.session_service.SessionService.end_others",
            side_effect=DatabaseError,
        ):
            response = change(browser, owner.external_id)

        assert response.status_code == 503
        owner.refresh_from_db()
        assert owner.check_password(OLD)

    def test_no_session_of_another_user_is_touched(self, browser, owner):
        other = User.objects.create_user(username="two@example.com", password=OLD)
        other_browser = SessionClient()
        other_browser.login(other.username, OLD)

        change(browser, owner.external_id)

        assert LoginSession.objects.filter(user=other).count() == 1


class TestChangeChecks:
    def test_a_wrong_current_password_is_refused_and_changes_nothing(
        self, browser, owner
    ):
        response = change(browser, owner.external_id, current="not the password!")

        assert error(response) == (
            400,
            "current_password_invalid",
            "The current password is wrong.",
        )
        assert pointer(response) == "/data/attributes/current_password"
        owner.refresh_from_db()
        assert owner.check_password(OLD)
        assert LoginSession.objects.count() == 1

    def test_a_wrong_current_password_with_a_weak_new_one_says_only_the_first_fault(
        self, browser, owner
    ):
        response = change(browser, owner.external_id, current="nope", new="123")

        assert error(response)[1] == "current_password_invalid"

    def test_a_current_password_over_256_characters_is_wrong_and_counts(
        self, browser, owner
    ):
        response = change(browser, owner.external_id, current="a" * 300)

        assert error(response)[1] == "current_password_invalid"

    @pytest.mark.parametrize("current", ["", "   "])
    def test_a_blank_current_password_is_a_validation_error_and_does_not_count(
        self, browser, owner, current
    ):
        for _ in range(7):
            response = change(browser, owner.external_id, current=current)
            assert error(response)[1] == "validation_error"

        assert change(browser, owner.external_id).status_code == 200

    def test_a_missing_current_password_is_a_validation_error(self, browser, owner):
        body = resource_body(
            "passwords",
            {"new_password": NEW},
            id=owner.external_id,
            relationships=user_link(owner.external_id),
        )

        response = browser.send("put", f"{PASSWORDS}/{owner.external_id}", body)

        assert error(response)[1] == "validation_error"
        assert pointer(response) == "/data/attributes/current_password"

    @pytest.mark.parametrize(
        "new",
        ["short1!", "elevenchar1", "password1234", "1234567890123", "x" * 257, "  "],
    )
    def test_each_broken_rule_gives_the_one_fixed_answer(self, browser, owner, new):
        response = change(browser, owner.external_id, new=new)

        assert error(response) == (400, "password_invalid", FIXED)
        assert pointer(response) == "/data/attributes/new_password"
        owner.refresh_from_db()
        assert owner.check_password(OLD)
        assert LoginSession.objects.count() == 1

    def test_the_new_password_may_not_resemble_the_user_name(self, browser, owner):
        assert error(change(browser, owner.external_id, new="boss@example.com"))[1] == (
            "password_invalid"
        )

    def test_a_new_password_equal_to_the_current_one_has_its_own_text(
        self, browser, owner
    ):
        response = change(browser, owner.external_id, new=OLD)

        assert error(response) == (400, "password_invalid", SAME)
        assert pointer(response) == "/data/attributes/new_password"
        assert LoginSession.objects.count() == 1

    def test_the_equal_check_compares_the_trimmed_values(self, browser, owner):
        response = change(browser, owner.external_id, new=f" {OLD} ")

        assert error(response)[2] == SAME

    def test_an_equal_pair_with_a_wrong_current_password_counts_as_wrong(
        self, browser, owner
    ):
        response = change(
            browser,
            owner.external_id,
            current="wrong wrong wrong",
            new="wrong wrong wrong",
        )

        assert error(response)[1] == "current_password_invalid"

    def test_spaces_around_both_passwords_are_dropped(self, browser, owner):
        response = change(
            browser, owner.external_id, current=f"  {OLD}", new=f"{NEW}  "
        )

        assert response.status_code == 200
        owner.refresh_from_db()
        assert owner.check_password(NEW)

    def test_neither_password_is_in_the_answer_or_the_log(self, browser, owner, caplog):
        response = change(browser, owner.external_id, current="nope", new="123")

        assert "nope" not in response.content.decode()
        assert "nope" not in caplog.text
        change(browser, owner.external_id)
        assert OLD not in caplog.text and NEW not in caplog.text


class TestChangeBody:
    def test_the_id_must_match_the_address(self, browser, owner):
        body = change_body(owner.external_id)
        body["data"]["id"] = "Abcdefgh12345678"

        response = browser.send("put", f"{PASSWORDS}/{owner.external_id}", body)

        assert response.status_code == 400
        assert pointer(response) == "/data/id"
        assert error(response)[2] == "The id must match the URL."

    def test_the_user_relationship_must_match_the_address(self, browser, owner):
        body = change_body(owner.external_id)
        body["data"]["relationships"] = user_link("Abcdefgh12345678")

        response = browser.send("put", f"{PASSWORDS}/{owner.external_id}", body)

        assert response.status_code == 400
        assert pointer(response) == "/data/relationships/user"
        owner.refresh_from_db()
        assert owner.check_password(OLD)

    def test_the_user_relationship_is_required(self, browser, owner):
        body = change_body(owner.external_id)
        del body["data"]["relationships"]

        response = browser.send("put", f"{PASSWORDS}/{owner.external_id}", body)

        assert response.status_code == 400
        assert pointer(response) == "/data/relationships/user"

    def test_the_user_relationship_must_name_a_user(self, browser, owner):
        body = change_body(owner.external_id)
        body["data"]["relationships"] = {
            "user": {"data": {"type": "sessions", "id": owner.external_id}}
        }

        response = browser.send("put", f"{PASSWORDS}/{owner.external_id}", body)

        assert response.status_code == 400

    def test_another_resource_type_is_refused(self, browser, owner):
        body = change_body(owner.external_id)
        body["data"]["type"] = "users"

        response = browser.send("put", f"{PASSWORDS}/{owner.external_id}", body)

        assert response.status_code == 400
        assert pointer(response) == "/data/type"

    def test_an_unknown_attribute_is_refused(self, browser, owner):
        body = change_body(owner.external_id, username="x@example.com")

        response = browser.send("put", f"{PASSWORDS}/{owner.external_id}", body)

        assert response.status_code == 400
        assert pointer(response) == "/data/attributes/username"
        assert error(response)[2] == "Unknown attribute."

    def test_a_password_that_is_not_text_is_refused(self, browser, owner):
        response = change(browser, owner.external_id, new=12345678901234)

        assert error(response)[1] == "validation_error"
        assert pointer(response) == "/data/attributes/new_password"

    def test_a_missing_new_password_is_a_validation_error(self, browser, owner):
        body = resource_body(
            "passwords",
            {"current_password": OLD},
            id=owner.external_id,
            relationships=user_link(owner.external_id),
        )

        response = browser.send("put", f"{PASSWORDS}/{owner.external_id}", body)

        assert error(response)[:2] == (400, "validation_error")

    def test_no_csrf_token_is_refused_and_changes_nothing(self, browser, owner):
        response = change(browser, owner.external_id, token=None)

        assert error(response)[:2] == (403, "csrf_failed")
        owner.refresh_from_db()
        assert owner.check_password(OLD)

    def test_a_query_is_refused(self, browser, owner):
        response = browser.send(
            "put",
            f"{PASSWORDS}/{owner.external_id}?x=1",
            change_body(owner.external_id),
        )

        assert error(response)[:2] == (400, "invalid_query_parameter")

    def test_a_database_error_is_a_503(self, browser, owner):
        with mock.patch.object(
            UserService, "set_password", side_effect=DatabaseError("down")
        ):
            response = change(browser, owner.external_id)

        assert error(response)[:2] == (503, "service_unavailable")

    def test_a_session_cookie_that_names_nothing_is_cleared(self, owner):
        client = SessionClient()
        client.fetch_csrf_cookie()
        client.cookies["smplfrm_session"] = "x" * 43

        response = change(client, owner.external_id)

        assert error(response)[:2] == (401, "authentication_required")
        assert response.cookies["smplfrm_session"]["max-age"] == 0


def _hash(token):
    from smplfrm.services.session_service import hash_token

    return hash_token(token)


def test_finish_setup_helper_matches_the_documented_steps():
    client, user_id = finish_setup()

    assert User.objects.get().external_id == user_id
    assert client.session_cookie is None
