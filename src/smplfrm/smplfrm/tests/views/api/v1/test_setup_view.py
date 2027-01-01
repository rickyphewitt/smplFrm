"""First-run setup, step 1: trade the setup code for the cookie (POST /setups).

The route is held to the rules a browser is: the CSRF token is enforced.
"""

import json
from datetime import datetime, timedelta
from unittest import mock

import pytest
from django.db import DatabaseError
from django.utils import timezone

from smplfrm.services.user_service import UserService
from smplfrm.models import LoginSession, SetupCode
from smplfrm.services.setup_service import SetupService
from smplfrm.tests.session_client import SessionClient, resource_body
from smplfrm.tests.setup_flow import (
    SETUPS,
    finish_setup,
    start_setup,
)

pytestmark = pytest.mark.django_db


def error(response):
    """The one error of a response, as (status, code, detail)."""
    errors = json.loads(response.content)["errors"]
    assert len(errors) == 1
    return response.status_code, errors[0]["code"], errors[0]["detail"]


def send_code(client, code):
    return client.send("post", SETUPS, resource_body("setups", {"setup_code": code}))


@pytest.fixture
def code():
    return SetupService().make_code()


@pytest.fixture
def browser():
    client = SessionClient()
    client.fetch_csrf_cookie()
    return client


class TestRightCode:
    def test_the_right_code_makes_a_grant_and_logs_nobody_in(self, browser, code):
        response = send_code(browser, code)

        assert response.status_code == 201
        document = json.loads(response.content)["data"]
        assert document["type"] == "setups"
        assert len(document["id"]) == 16
        assert set(document["attributes"]) == {"expires"}
        assert "relationships" not in document
        assert "smplfrm_session" not in response.cookies
        assert not LoginSession.objects.exists()
        assert response["Cache-Control"] == "no-store"

    def test_the_grant_cookie_is_http_only_and_lasts_thirty_minutes(
        self, browser, code
    ):
        response = send_code(browser, code)

        cookie = response.cookies["smplfrm_setup"]
        assert cookie["max-age"] == 1800
        assert cookie["httponly"]
        assert cookie["samesite"] == "Lax"
        assert cookie["path"] == "/"
        assert not cookie["secure"]

    def test_the_cookie_is_secure_when_the_address_is_https(
        self, browser, code, settings
    ):
        settings.SMPL_FRM_PROTOCOL = "https://"

        response = send_code(browser, code)

        assert response.cookies["smplfrm_setup"]["secure"]

    def test_the_cookie_is_signed_and_names_the_setup_by_its_public_id(
        self, browser, code
    ):
        response = send_code(browser, code)

        value = response.cookies["smplfrm_setup"].value
        setup = SetupCode.objects.get()
        public_id, _time, signature = value.split(":")
        assert public_id == setup.external_id
        assert signature
        assert json.loads(response.content)["data"]["id"] == setup.external_id
        # Nothing about the cookie is stored: the row holds no cookie value.
        assert value not in str(list(SetupCode.objects.values()))

    def test_the_answer_shows_when_the_cookie_stops_working(self, browser, code):
        before = timezone.now()

        response = send_code(browser, code)

        shown = json.loads(response.content)["data"]["attributes"]["expires"]
        expires = datetime.fromisoformat(shown)
        assert before + timedelta(minutes=29) < expires < before + timedelta(minutes=31)

    def test_the_csrf_value_is_not_changed(self, browser, code):
        token = browser.csrf_token

        response = send_code(browser, code)

        assert "smplfrm_csrf" not in response.cookies
        assert browser.csrf_token == token

    def test_the_code_is_not_single_use(self, browser, code):
        first = send_code(browser, code)
        second = send_code(browser, code)

        assert first.status_code == second.status_code == 201
        assert SetupCode.objects.count() == 1

    def test_case_spaces_and_dashes_do_not_matter(self, browser, code):
        typed = f" {code[:4].lower()}-{code[4:].lower()} "

        assert send_code(browser, typed).status_code == 201

    def test_the_code_is_stored_only_as_a_hash(self, code):
        stored = SetupCode.objects.get().code_hash

        assert code not in stored
        assert stored != code

    def test_a_new_code_replaces_the_old_one(self, browser, code):
        newer = SetupService().make_code()

        assert newer != code
        assert SetupCode.objects.count() == 1
        assert error(send_code(browser, code))[1] == "setup_code_invalid"
        assert send_code(browser, newer).status_code == 201


class TestWrongCode:
    def test_a_wrong_code_is_refused_and_creates_nothing(self, browser, code):
        response = send_code(browser, "WRONGCOD")

        assert error(response) == (
            403,
            "setup_code_invalid",
            "The setup code is wrong.",
        )
        pointer = json.loads(response.content)["errors"][0]["source"]["pointer"]
        assert pointer == "/data/attributes/setup_code"
        assert "smplfrm_setup" not in response.cookies

    def test_no_code_stored_is_a_wrong_code(self, browser):
        assert error(send_code(browser, "ABCDEFGH"))[1] == "setup_code_invalid"

    def test_the_answer_never_says_how_close_the_code_was(self, browser, code):
        near = code[:-1] + ("2" if code[-1] != "2" else "3")

        far = send_code(browser, "ZZZZZZZZ")
        close = send_code(browser, near)

        assert far.content == close.content


class TestLock:
    def wrong(self, browser, times):
        for _ in range(times):
            assert error(send_code(browser, "WRONGCOD"))[1] == "setup_code_invalid"

    def test_the_sixth_try_after_five_wrong_codes_is_refused_even_if_right(
        self, browser, code
    ):
        self.wrong(browser, 5)

        response = send_code(browser, code)

        assert error(response)[:2] == (429, "rate_limited")
        assert error(response)[2] == "Request was throttled."
        assert response["Retry-After"] == "900"
        assert "smplfrm_setup" not in response.cookies

    def test_four_wrong_codes_do_not_lock(self, browser, code):
        self.wrong(browser, 4)

        assert send_code(browser, code).status_code == 201

    def test_a_right_code_does_not_clear_the_wrong_codes(self, browser, code):
        self.wrong(browser, 4)
        assert send_code(browser, code).status_code == 201

        assert error(send_code(browser, "WRONGCOD"))[1] == "setup_code_invalid"

        assert error(send_code(browser, code))[:2] == (429, "rate_limited")

    def test_a_right_code_sets_the_count_of_calls_back_to_zero(self, browser, code):
        SetupCode.objects.update(calls=7)

        assert send_code(browser, code).status_code == 201

        assert SetupCode.objects.get().calls == 0

    def test_the_wait_counts_down_and_the_lock_ends_fifteen_minutes_after_the_fifth(
        self, browser, code
    ):
        self.wrong(browser, 5)
        ends = SetupCode.objects.get().locked_until

        later = send_code_at(browser, code, ends - timedelta(seconds=600))
        assert later["Retry-After"] == "600"
        assert later.status_code == 429
        after = send_code_at(browser, code, ends + timedelta(seconds=1))
        assert after.status_code == 201

    def test_a_start_makes_a_new_code_and_clears_the_lock(self, browser, code):
        self.wrong(browser, 5)
        assert error(send_code(browser, code))[:2] == (429, "rate_limited")

        newer = SetupService().make_code()

        fresh = SetupCode.objects.get()
        assert (fresh.failed_count, fresh.window_started, fresh.locked_until) == (
            0,
            None,
            None,
        )
        assert send_code(browser, newer).status_code == 201

    def test_a_start_forgets_wrong_codes_that_did_not_lock_yet(self, browser, code):
        self.wrong(browser, 4)

        newer = SetupService().make_code()
        self.wrong(browser, 4)

        assert send_code(browser, newer).status_code == 201

    def test_clearing_the_cache_does_not_end_the_lock(self, browser, code):
        from django.core.cache import cache

        self.wrong(browser, 5)
        cache.clear()

        assert error(send_code(browser, code))[:2] == (429, "rate_limited")

    def test_wrong_codes_older_than_the_window_do_not_count(self, browser, code):
        self.wrong(browser, 4)
        SetupCode.objects.update(window_started=timezone.now() - timedelta(minutes=16))

        self.wrong(browser, 4)

        assert send_code(browser, code).status_code == 201

    def test_the_window_runs_from_the_first_wrong_code(self, browser, code):
        start = timezone.now()
        for minutes in [0, 5, 10, 14, 14.5]:
            moment = start + timedelta(minutes=minutes)
            with mock.patch("django.utils.timezone.now", return_value=moment):
                assert error(send_code(browser, "WRONGCOD"))[1] == "setup_code_invalid"

        later = start + timedelta(minutes=14.6)
        assert send_code_at(browser, code, later).status_code == 429

    def test_five_wrong_codes_spread_over_more_than_the_window_do_not_lock(
        self, browser, code
    ):
        start = timezone.now()
        for minutes in [0, 8, 16, 17, 18]:
            moment = start + timedelta(minutes=minutes)
            with mock.patch("django.utils.timezone.now", return_value=moment):
                assert error(send_code(browser, "WRONGCOD"))[1] == "setup_code_invalid"

        assert (
            send_code_at(browser, code, start + timedelta(minutes=19)).status_code
            == 201
        )

    def test_the_count_is_raised_by_one_statement_and_never_loses_a_code(
        self, browser, code
    ):
        from smplfrm.services.setup_service import SetupService

        service = SetupService()
        for _ in range(3):
            service._record_failure()

        # Another worker that read the row before these counts still adds to it.
        stale = SetupCode.objects.get()
        service._record_failure()
        assert stale.failed_count == 3
        assert SetupCode.objects.get().failed_count == 4

    def test_a_lock_does_not_touch_display_requests(self, browser, code):
        self.wrong(browser, 5)

        assert browser.get("/health").status_code == 200

    def test_a_body_that_is_not_valid_is_not_counted(self, browser, code):
        for _ in range(6):
            response = browser.send("post", SETUPS, resource_body("setups", {}))
            assert response.status_code == 400

        assert send_code(browser, code).status_code == 201


def send_code_at(browser, code, moment):
    with mock.patch("django.utils.timezone.now", return_value=moment):
        return send_code(browser, code)


class TestClosed:
    def test_setup_is_closed_once_an_administrator_can_log_in(self, browser, code):
        finish_setup(SessionClient())

        response = send_code(browser, code)

        assert error(response) == (403, "forbidden", "Access denied")

    def test_a_closed_setup_answers_before_the_lock(self, browser, code, email_user):
        SetupCode.objects.update(locked_until=timezone.now() + timedelta(minutes=5))
        email_user.groups.add(UserService.admin_group())

        assert error(send_code(browser, code))[1] == "forbidden"

    def test_an_administrator_without_a_password_leaves_setup_open(
        self, browser, code, django_user_model
    ):
        user = django_user_model.objects.create_user(username="half@example.com")
        user.groups.add(UserService.admin_group())

        assert send_code(browser, code).status_code == 201

    def test_a_plain_user_with_a_password_does_not_close_setup(
        self, browser, code, email_user
    ):
        assert send_code(browser, code).status_code == 201


class TestBody:
    def test_no_csrf_token_is_refused(self, code):
        client = SessionClient()
        client.fetch_csrf_cookie()

        response = client.send(
            "post", SETUPS, resource_body("setups", {"setup_code": code}), token=None
        )

        assert error(response)[:2] == (403, "csrf_failed")

    def test_a_wrong_origin_is_refused(self, browser, code):
        response = browser.send(
            "post",
            SETUPS,
            resource_body("setups", {"setup_code": code}),
            HTTP_ORIGIN="https://example.org",
        )

        assert error(response)[:2] == (403, "csrf_failed")

    def test_the_csrf_check_comes_before_the_closed_check(self, code):
        finish_setup(SessionClient())
        client = SessionClient()
        client.fetch_csrf_cookie()

        response = client.send(
            "post", SETUPS, resource_body("setups", {"setup_code": code}), token=None
        )

        assert error(response)[1] == "csrf_failed"

    @pytest.mark.parametrize(
        "attributes, pointer",
        [
            ({}, "/data/attributes/setup_code"),
            ({"setup_code": ""}, "/data/attributes/setup_code"),
            ({"setup_code": 12345678}, "/data/attributes/setup_code"),
            (
                {"setup_code": "ABCDEFGH", "username": "a@example.com"},
                "/data/attributes/username",
            ),
            (
                {"setup_code": "ABCDEFGH", "password": "x"},
                "/data/attributes/password",
            ),
        ],
    )
    def test_a_bad_body_is_a_validation_error_and_is_not_a_wrong_code(
        self, browser, code, attributes, pointer
    ):
        response = browser.send("post", SETUPS, resource_body("setups", attributes))

        assert response.status_code == 400
        item = json.loads(response.content)["errors"][0]
        assert item["code"] == "validation_error"
        assert item["source"]["pointer"] == pointer
        assert SetupCode.objects.get().failed_count == 0

    def test_an_id_in_the_body_is_refused(self, browser, code):
        response = browser.send(
            "post",
            SETUPS,
            resource_body("setups", {"setup_code": code}, id="Abcdefgh12345678"),
        )

        item = json.loads(response.content)["errors"][0]
        assert response.status_code == 400
        assert item["source"]["pointer"] == "/data/id"

    def test_another_resource_type_is_refused(self, browser, code):
        response = browser.send(
            "post", SETUPS, resource_body("sessions", {"setup_code": code})
        )

        assert response.status_code == 400
        assert json.loads(response.content)["errors"][0]["code"] == "validation_error"

    def test_a_query_is_refused(self, browser, code):
        response = browser.send(
            "post",
            f"{SETUPS}?page[number]=1",
            resource_body("setups", {"setup_code": code}),
        )

        assert error(response)[:2] == (400, "invalid_query_parameter")

    @pytest.mark.parametrize("method", ["get", "put", "patch", "delete"])
    def test_only_post_is_allowed(self, browser, method):
        response = browser.send(method, SETUPS)

        assert error(response)[:2] == (405, "method_not_allowed")

    def test_a_wrong_media_type_is_refused(self, browser, code):
        response = browser.post(
            SETUPS,
            data=json.dumps({"data": {"type": "setups"}}),
            content_type="application/json",
            HTTP_ACCEPT="application/vnd.api+json",
            HTTP_X_CSRFTOKEN=browser.csrf_token,
        )

        assert response.status_code == 415

    def test_a_database_error_is_a_503(self, browser, code):
        with mock.patch.object(
            SetupService, "redeem", side_effect=DatabaseError("down")
        ):
            response = send_code(browser, code)

        assert error(response)[:2] == (503, "service_unavailable")

    def test_the_grant_makes_no_session_and_changes_no_older_route(self):
        client, response = start_setup()

        assert response.status_code == 201
        assert client.get("/api/v1/themes", HTTP_ACCEPT="application/vnd.api+json")
        assert not LoginSession.objects.exists()
