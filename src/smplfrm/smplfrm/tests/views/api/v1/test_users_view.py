"""Users: make the first account (setup step 2), list and read users.

Making a user works only for the holder of the setup cookie. Reading needs a
login.
"""

import json

import pytest
from django.contrib.auth.models import Group
from accounts.models import User
from django.db import DatabaseError
from unittest import mock

from smplfrm.models import LoginSession, SetupCode
from smplfrm.services.setup_service import SETUP_MAX_CALLS, SetupService
from smplfrm.services.user_service import UserService
from smplfrm.tests.session_client import (
    SessionClient,
    resource_body,
)
from smplfrm.tests.setup_flow import (
    SETUP_EMAIL,
    USERS,
    answer,
    finish_setup,
    make_first_user,
    start_setup,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _fast_password_hashing(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


def error(response):
    errors = json.loads(response.content)["errors"]
    assert len(errors) == 1
    return response.status_code, errors[0]["code"], errors[0]["detail"]


@pytest.fixture
def granted():
    """A browser that holds the setup cookie."""
    client, response = start_setup()
    assert response.status_code == 201
    return client


def log_in(client, username=SETUP_EMAIL, password="a long and unusual passphrase"):
    from smplfrm.tests.session_client import login_body

    response = client.send("post", "/api/v1/login", login_body(username, password))
    assert response.status_code == 201, response.content
    return response


@pytest.fixture
def admin_browser():
    """A browser logged in as the administrator that setup made."""
    client, _ = finish_setup()
    log_in(client)
    return client


class TestMakeTheFirstAccount:
    def test_the_grant_holder_makes_an_administrator_with_no_password(self, granted):
        response = make_first_user(granted)

        assert response.status_code == 201
        document = answer(response)["data"]
        assert document["type"] == "users"
        assert len(document["id"]) == 16
        assert document["attributes"] == {
            "username": SETUP_EMAIL,
            "groups": ["admin"],
        }
        assert "relationships" not in document
        user = User.objects.get(external_id=document["id"])
        assert not user.has_usable_password()
        assert list(user.groups.values_list("name", flat=True)) == ["admin"]
        assert user.has_perm("accounts.administer")
        assert not UserService.admin_exists()
        assert response["Cache-Control"] == "no-store"
        assert "smplfrm_session" not in response.cookies
        assert not LoginSession.objects.exists()

    def test_a_run_that_stops_after_this_step_leaves_setup_open_and_login_refused(
        self, granted
    ):
        made = answer(make_first_user(granted))["data"]
        probe = SessionClient()

        response = probe.fetch_csrf_cookie()
        attempt = probe.login(SETUP_EMAIL, "any password at all")
        _, code_response = start_setup(code=None)

        assert error(response)[:2] == (401, "setup_required")
        assert error(attempt)[:2] == (401, "invalid_credentials")
        assert code_response.status_code == 201
        assert made["id"]

    def test_the_address_is_stored_in_lower_case_in_the_user_name_only(self, granted):
        response = make_first_user(granted, "Owner@Example.COM")

        user = User.objects.get()
        assert user.username == "owner@example.com"
        assert user.email == ""
        assert answer(response)["data"]["attributes"]["username"] == "owner@example.com"

    def test_the_user_is_not_staff_and_not_a_superuser(self, granted):
        make_first_user(granted)

        user = User.objects.get()
        assert not user.is_staff and not user.is_superuser

    def test_the_setup_is_bound_to_the_new_user(self, granted):
        response = make_first_user(granted)

        setup = SetupCode.objects.get()
        assert setup.pending_user.external_id == answer(response)["data"]["id"]

    @pytest.mark.parametrize(
        "username",
        [
            "not an email",
            "a@",
            "@example.com",
            "",
            " owner@example.com",
            "x" * 150 + "@a.io",
        ],
    )
    def test_a_name_that_is_not_an_email_address_is_refused(self, granted, username):
        response = make_first_user(granted, username)

        assert response.status_code == 400
        item = json.loads(response.content)["errors"][0]
        assert item["code"] in {"username_invalid", "validation_error"}
        assert item["source"]["pointer"] == "/data/attributes/username"
        assert not User.objects.exists()

    def test_the_text_for_a_bad_address_is_fixed(self, granted):
        assert error(make_first_user(granted, "nope")) == (
            400,
            "username_invalid",
            "Enter a valid email address.",
        )

    def test_150_characters_are_allowed_and_151_are_not(self, granted):
        ok = "a" * 138 + "@example.com"
        assert len(ok) == 150
        assert make_first_user(granted, ok).status_code == 201
        assert error(make_first_user(granted, "a" + ok))[1] == "username_invalid"

    def test_an_address_of_another_user_is_refused_and_changes_nothing(
        self, granted, email_user
    ):
        response = make_first_user(granted, email_user.username.upper())

        assert error(response) == (
            400,
            "username_invalid",
            "This email address is already in use.",
        )
        assert User.objects.count() == 1

    def test_a_second_run_replaces_the_account_that_was_left_without_a_password(
        self, granted
    ):
        first = answer(make_first_user(granted))["data"]["id"]

        second = answer(make_first_user(granted))["data"]["id"]

        assert first != second
        assert User.objects.count() == 1
        assert User.objects.get().external_id == second
        assert SetupCode.objects.get().pending_user.external_id == second

    def test_the_replaced_account_can_use_its_own_address_again(self, granted):
        make_first_user(granted)

        assert make_first_user(granted).status_code == 201

    def test_a_failure_leaves_no_user_and_no_group(self, granted):
        with mock.patch.object(UserService, "admin_group", side_effect=DatabaseError):
            response = make_first_user(granted)

        assert response.status_code == 503
        assert not User.objects.exists()
        assert SetupCode.objects.get().pending_user is None

    def test_a_refused_second_run_keeps_the_first_account(self, granted, email_user):
        make_first_user(granted, "left@example.com")

        response = make_first_user(granted, email_user.username)

        assert response.status_code == 400
        assert User.objects.filter(username="left@example.com").exists()

    def test_a_group_cannot_be_sent(self, granted):
        response = granted.send(
            "post",
            USERS,
            resource_body(
                "users",
                {"username": SETUP_EMAIL, "groups": ["admin"]},
            ),
        )

        assert response.status_code == 400
        assert not User.objects.exists()

    @pytest.mark.parametrize("member", ["password", "is_staff", "email"])
    def test_any_other_attribute_is_refused(self, granted, member):
        response = granted.send(
            "post",
            USERS,
            resource_body("users", {"username": SETUP_EMAIL, member: "x"}),
        )

        assert response.status_code == 400
        assert (
            json.loads(response.content)["errors"][0]["source"]["pointer"]
            == f"/data/attributes/{member}"
        )

    def test_the_grant_allows_ten_calls_and_the_eleventh_is_refused(self, granted):
        for _ in range(SETUP_MAX_CALLS):
            assert make_first_user(granted).status_code == 201

        response = make_first_user(granted)

        assert error(response)[:2] == (429, "rate_limited")
        # The count lasts until setup finishes or the server starts again,
        # so there is no time to wait.
        assert "Retry-After" not in response

    def test_the_right_setup_code_gives_the_ten_calls_back(self, granted):
        code = granted.setup_code
        for _ in range(SETUP_MAX_CALLS):
            assert make_first_user(granted).status_code == 201
        assert error(make_first_user(granted))[1] == "rate_limited"

        # A wrong code does not give calls back.
        _, wrong = start_setup(granted, code="WRONGCOD")
        assert error(wrong)[1] == "setup_code_invalid"
        assert error(make_first_user(granted))[1] == "rate_limited"

        _, right = start_setup(granted, code=code)
        assert right.status_code == 201
        assert SetupCode.objects.get().calls == 0
        for _ in range(SETUP_MAX_CALLS):
            assert make_first_user(granted).status_code == 201
        assert error(make_first_user(granted))[1] == "rate_limited"

    def test_a_refused_call_counts_too(self, granted):
        for _ in range(SETUP_MAX_CALLS):
            assert make_first_user(granted, "nope").status_code == 400

        assert error(make_first_user(granted))[1] == "rate_limited"


class TestWithoutAGrant:
    def test_no_cookie_is_forbidden(self):
        client = SessionClient()
        client.fetch_csrf_cookie()

        assert error(make_first_user(client)) == (403, "forbidden", "Access denied")

    def test_a_made_up_cookie_is_forbidden(self):
        client = SessionClient()
        client.fetch_csrf_cookie()
        client.cookies["smplfrm_setup"] = "x" * 43

        assert error(make_first_user(client))[1] == "forbidden"

    def test_an_old_cookie_is_forbidden(self, granted):
        from datetime import timedelta

        from django.utils import timezone

        moment = timezone.now() + timedelta(minutes=31)
        with mock.patch("time.time", return_value=moment.timestamp()):
            assert error(make_first_user(granted))[1] == "forbidden"

    def test_a_cookie_signed_with_another_key_is_forbidden(self, granted):
        from django.core import signing

        setup = SetupCode.objects.get()
        forged = signing.TimestampSigner(key="not the key", salt="smplfrm.setup").sign(
            setup.external_id
        )
        granted.cookies["smplfrm_setup"] = forged

        assert error(make_first_user(granted))[1] == "forbidden"

    def test_a_cookie_with_a_changed_id_is_forbidden(self, granted):
        value = granted.cookies["smplfrm_setup"].value
        granted.cookies["smplfrm_setup"] = "Abcdefgh12345678" + value[16:]

        assert error(make_first_user(granted))[1] == "forbidden"

    def test_an_unsigned_cookie_that_is_just_the_id_is_forbidden(self, granted):
        granted.cookies["smplfrm_setup"] = SetupCode.objects.get().external_id

        assert error(make_first_user(granted))[1] == "forbidden"

    def test_a_cookie_of_a_setup_that_ended_is_forbidden(self, granted):
        SetupService().make_code()

        assert error(make_first_user(granted))[1] == "forbidden"

    def test_a_cookie_of_a_finished_setup_is_forbidden(self, granted):
        # Setup finished some other way: an administrator can log in now.
        admin = User.objects.create_user(username="a@example.com", password="x" * 14)
        admin.groups.add(UserService.admin_group())

        assert error(make_first_user(granted))[1] == "forbidden"
        assert User.objects.count() == 1

    def test_a_logged_in_administrator_is_forbidden(self, admin_browser):
        assert error(make_first_user(admin_browser, "more@example.com")) == (
            403,
            "forbidden",
            "Access denied",
        )
        assert User.objects.count() == 1

    def test_a_frame_cookie_is_not_the_setup_cookie(self):
        from smplfrm.services.frame_service import COOKIE_NAME, FrameService

        _, credential = FrameService().register("Browser", "10.0.0.1")
        client = SessionClient()
        client.fetch_csrf_cookie()
        client.cookies[COOKIE_NAME] = credential

        assert error(make_first_user(client))[1] == "forbidden"

    def test_the_csrf_token_is_checked_first(self):
        client = SessionClient()
        client.fetch_csrf_cookie()

        response = client.send(
            "post", USERS, resource_body("users", {"username": SETUP_EMAIL}), token=None
        )

        assert error(response)[1] == "csrf_failed"

    def test_a_database_error_is_a_503(self, granted):
        with mock.patch.object(
            UserService, "create_first_admin", side_effect=DatabaseError("down")
        ):
            assert error(make_first_user(granted))[:2] == (503, "service_unavailable")


class TestReadUsers:
    def test_an_administrator_reads_the_list(self, admin_browser):
        response = admin_browser.get(
            "/api/v1/users", HTTP_ACCEPT="application/vnd.api+json"
        )

        assert response.status_code == 200
        body = json.loads(response.content)
        assert [row["attributes"] for row in body["data"]] == [
            {"username": SETUP_EMAIL, "groups": ["admin"]}
        ]
        assert "relationships" not in body["data"][0]
        assert "pagination" in body["meta"]
        assert response["Cache-Control"] == "no-store"

    def test_a_user_who_may_not_administer_cannot_read_the_list(self, email_user):
        client = SessionClient()
        client.login()

        response = client.get("/api/v1/users", HTTP_ACCEPT="application/vnd.api+json")

        assert error(response) == (403, "forbidden", "Access denied")

    def test_a_user_reads_their_own_record_and_the_groups_are_empty(self, email_user):
        client = SessionClient()
        client.login()

        response = client.get(
            f"/api/v1/users/{email_user.external_id}",
            HTTP_ACCEPT="application/vnd.api+json",
        )

        assert response.status_code == 200
        document = json.loads(response.content)["data"]
        assert document["id"] == email_user.external_id
        assert document["attributes"]["groups"] == []

    def test_after_the_four_steps_the_detail_lists_the_admin_group(self, admin_browser):
        user = User.objects.get()

        response = admin_browser.get(
            f"/api/v1/users/{user.external_id}", HTTP_ACCEPT="application/vnd.api+json"
        )

        assert json.loads(response.content)["data"]["attributes"]["groups"] == ["admin"]

    def test_a_user_cannot_read_another_user(self, email_user):
        other = User.objects.create_user(username="two@example.com", password="x" * 14)
        client = SessionClient()
        client.login()

        response = client.get(
            f"/api/v1/users/{other.external_id}", HTTP_ACCEPT="application/vnd.api+json"
        )

        assert error(response) == (403, "forbidden", "Access denied")

    def test_an_administrator_reads_any_user(self, admin_browser):
        other = User.objects.create_user(username="two@example.com", password="x" * 14)

        response = admin_browser.get(
            f"/api/v1/users/{other.external_id}", HTTP_ACCEPT="application/vnd.api+json"
        )

        assert response.status_code == 200

    def test_an_unknown_id_is_forbidden_not_missing(self, admin_browser):
        response = admin_browser.get(
            "/api/v1/users/NoSuchUser123456", HTTP_ACCEPT="application/vnd.api+json"
        )

        assert error(response)[:2] == (403, "forbidden")

    def test_every_group_of_the_user_is_listed_by_name(self, admin_browser):
        user = User.objects.get()
        user.groups.add(Group.objects.create(name="visitors"))

        response = admin_browser.get(
            f"/api/v1/users/{user.external_id}", HTTP_ACCEPT="application/vnd.api+json"
        )

        document = json.loads(response.content)["data"]
        assert document["attributes"]["groups"] == ["admin", "visitors"]
        assert "relationships" not in document

    def test_no_login_is_a_401_that_says_setup_is_needed(self):
        client = SessionClient()

        for url in ["/api/v1/users", "/api/v1/users/Abcdefgh12345678"]:
            response = client.get(url, HTTP_ACCEPT="application/vnd.api+json")
            assert error(response)[:2] == (401, "setup_required")

    def test_no_login_is_a_401_that_says_to_log_in_once_an_admin_exists(
        self, admin_browser
    ):
        client = SessionClient()

        response = client.get("/api/v1/users", HTTP_ACCEPT="application/vnd.api+json")

        assert error(response)[:2] == (401, "authentication_required")

    def test_a_grant_cannot_read_users(self, granted):
        make_first_user(granted)

        response = granted.get("/api/v1/users", HTTP_ACCEPT="application/vnd.api+json")

        assert error(response)[:2] == (401, "setup_required")

    def test_no_password_or_hash_or_other_column_is_ever_shown(self, admin_browser):
        response = admin_browser.get(
            "/api/v1/users", HTTP_ACCEPT="application/vnd.api+json"
        )

        text = response.content.decode()
        for word in [
            "password",
            "pbkdf2",
            "email",
            "is_staff",
            "last_login",
            "is_active",
        ]:
            assert word not in text

    def test_the_list_takes_a_page_number_and_nothing_else(self, admin_browser):
        accept = {"HTTP_ACCEPT": "application/vnd.api+json"}

        assert (
            admin_browser.get("/api/v1/users?page[number]=1", **accept).status_code
            == 200
        )
        for query in ["sort=username", "include=groups", "filter[role]=admin", "x=1"]:
            response = admin_browser.get(f"/api/v1/users?{query}", **accept)
            assert error(response)[:2] == (400, "invalid_query_parameter"), query

    def test_the_detail_takes_no_query(self, admin_browser):
        user = User.objects.get()

        response = admin_browser.get(
            f"/api/v1/users/{user.external_id}?page[number]=1",
            HTTP_ACCEPT="application/vnd.api+json",
        )

        assert error(response)[:2] == (400, "invalid_query_parameter")

    @pytest.mark.parametrize("method", ["put", "patch", "delete"])
    def test_a_user_cannot_be_changed_or_removed_through_the_api(
        self, admin_browser, method
    ):
        user = User.objects.get()

        for url in ["/api/v1/users", f"/api/v1/users/{user.external_id}"]:
            response = admin_browser.send(method, url)
            assert error(response)[:2] == (405, "method_not_allowed"), (method, url)

    def test_a_soft_deleted_user_is_not_listed(self, admin_browser):
        extra = User.objects.create_user(username="gone@example.com", password="x" * 14)
        UserService().delete(extra.external_id)

        body = json.loads(
            admin_browser.get(
                "/api/v1/users", HTTP_ACCEPT="application/vnd.api+json"
            ).content
        )

        assert [row["attributes"]["username"] for row in body["data"]] == [SETUP_EMAIL]
