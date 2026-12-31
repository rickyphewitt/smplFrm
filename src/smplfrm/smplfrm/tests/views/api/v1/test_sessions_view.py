"""Login, logout, the sessions list and ending a session.

The routes are held to the same rules a browser is: the CSRF token and the
address check are enforced, so the tests use a client that does not skip them.
"""

import hashlib
import json
from datetime import timedelta
from unittest import mock
from urllib.parse import unquote

import pytest
from django.conf import settings
from accounts.models import User
from django.db import DatabaseError
from django.test import override_settings
from django.utils import timezone

from smplfrm.services.role_service import RoleService
from smplfrm.models import Frame, FrameState, LoginSession
from smplfrm.services.frame_service import COOKIE_NAME, FrameService
from smplfrm.services.session_service import (
    MAX_LIVE_SESSIONS,
    SessionService,
)
from smplfrm.tests.session_client import (
    JSONAPI,
    SESSION_PASSWORD,
    SESSION_USERNAME,
    SessionClient,
    login_body,
)

LOGIN = "/api/v1/login"
LOGOUT = "/api/v1/logout"
SESSIONS = "/api/v1/sessions"
TOKEN_DETAIL = "CSRF check failed. Reload the page and try again."
ADDRESS_DETAIL = (
    "This address does not match the server's address setting. "
    "Open the address you set up."
)
UNAUTHENTICATED = 'Session realm="smplfrm"'

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _fast_password_hashing(settings):
    """Logs in dozens of times; the real hasher is slow on purpose."""
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


def body(response):
    return json.loads(response.content)


def error(response):
    """The one error of a response, as (status, code, detail)."""
    errors = body(response)["errors"]
    assert len(errors) == 1
    return response.status_code, errors[0]["code"], errors[0]["detail"]


def make_admin(user):
    """Gives the user a usable password and the administrator role."""
    user.roles.add(RoleService().create({"name": "admin"}))
    return user


def other_user(name="second@example.com"):
    return User.objects.create_user(username=name, password=SESSION_PASSWORD)


def start_session(user, used_ago=timedelta(0)):
    """Makes a session straight through the service; returns (cookie, row).

    Faster than a login and lets a test choose when the session was last used.
    """
    row = SessionService().create(
        {"user": user, "ip": "10.0.0.9", "user_agent": "Test Browser/1.0"}
    )
    LoginSession.objects.filter(pk=row.pk).update(last_seen=timezone.now() - used_ago)
    return row.cookie_value, LoginSession.objects.get(pk=row.pk)


def browser_with(token):
    client = SessionClient()
    client.cookies["smplfrm_session"] = token
    return client


class TestLogin:
    def test_answers_201_with_the_session_as_one_list_row(
        self, anonymous_client, email_user
    ):
        client = anonymous_client
        client.fetch_csrf_cookie()
        before = client.csrf_token
        response = client.send(
            "post",
            LOGIN,
            login_body(),
            HTTP_USER_AGENT="Test Browser/1.0",
            REMOTE_ADDR="192.168.1.42",
        )

        assert response.status_code == 201
        assert response["Content-Type"].startswith(JSONAPI)
        assert response["Cache-Control"] == "no-store"
        data = body(response)["data"]
        assert set(data) == {"type", "id", "attributes", "relationships"}
        assert data["type"] == "sessions"
        assert len(data["id"]) == 16
        assert set(data["attributes"]) == {"created", "last_seen", "user_agent", "ip"}
        assert data["attributes"]["created"] == data["attributes"]["last_seen"]
        assert data["attributes"]["user_agent"] == "Test Browser/1.0"
        assert data["attributes"]["ip"] == "192.168.1.42"
        assert data["relationships"] == {
            "user": {"data": {"type": "users", "id": email_user.external_id}}
        }
        # The same row, shaped by the same serializer, as the list shows it.
        listed = body(client.send("get", SESSIONS))["data"]
        assert listed == [data]
        # The CSRF value changes at login.
        assert client.csrf_token != before

    def test_sets_the_session_cookie_and_keeps_only_its_hash(
        self, anonymous_client, email_user
    ):
        response = anonymous_client.login()

        morsel = response.cookies["smplfrm_session"]
        assert len(morsel.value) == 43
        # The cookie lasts until the session ends: a month, less the moment
        # the request took.
        month = 30 * 24 * 60 * 60
        assert month - 10 <= morsel["max-age"] <= month
        assert morsel["httponly"]
        assert morsel["samesite"] == "Lax"
        assert morsel["path"] == "/"
        assert not morsel["secure"]
        row = LoginSession.objects.get()
        assert row.token_hash == hashlib.sha256(morsel.value.encode()).hexdigest()
        assert morsel.value not in response.content.decode()
        assert row.token_hash not in response.content.decode()
        assert row.external_id != morsel.value

    def test_cookies_are_secure_when_the_configured_address_is_https(
        self, anonymous_client, email_user
    ):
        with override_settings(SMPL_FRM_PROTOCOL="https://"):
            response = anonymous_client.login()

        assert response.cookies["smplfrm_session"]["secure"]

    def test_the_csrf_cookie_is_readable_by_the_page_and_lasts_a_year(
        self, anonymous_client
    ):
        response = anonymous_client.fetch_csrf_cookie()

        morsel = response.cookies["smplfrm_csrf"]
        assert not morsel["httponly"]
        assert morsel["samesite"] == "Lax"
        assert morsel["path"] == "/"
        assert morsel["max-age"] == 60 * 60 * 24 * 364

    @pytest.mark.parametrize(
        "username, password",
        [
            (SESSION_USERNAME, "wrong password"),
            ("nobody@example.com", SESSION_PASSWORD),
            (SESSION_USERNAME, "x" * 257),
            ("a" * 140 + "@example.com", SESSION_PASSWORD),
            ("owner", SESSION_PASSWORD),
        ],
    )
    def test_every_refusal_is_the_same_401(
        self, anonymous_client, email_user, username, password
    ):
        User.objects.create_user(username="owner", password=SESSION_PASSWORD)

        response = anonymous_client.login(username, password)

        assert error(response) == (
            401,
            "invalid_credentials",
            "Email or password is incorrect.",
        )
        assert "WWW-Authenticate" not in response
        assert "smplfrm_session" not in response.cookies

    def test_a_refusal_has_one_body_for_every_reason(
        self, anonymous_client, email_user
    ):
        bodies = {
            anonymous_client.login(user, password).content
            for user, password in [
                (SESSION_USERNAME, "wrong password"),
                ("nobody@example.com", "whatever"),
                ("not an email", "whatever"),
            ]
        }

        assert len(bodies) == 1

    def test_the_name_is_compared_in_lower_case(self, anonymous_client, email_user):
        response = anonymous_client.login(SESSION_USERNAME.upper(), SESSION_PASSWORD)

        assert response.status_code == 201

    def test_refuses_an_account_that_is_switched_off(
        self, anonymous_client, email_user
    ):
        User.objects.filter(pk=email_user.pk).update(is_active=False)

        assert anonymous_client.login().status_code == 401

    def test_refuses_an_account_with_no_usable_password(
        self, anonymous_client, email_user
    ):
        email_user.set_unusable_password()
        email_user.save()

        assert anonymous_client.login(password="").status_code == 400
        assert anonymous_client.login(password="anything").status_code == 401

    def test_refuses_a_name_that_is_not_an_email_even_with_the_right_password(
        self, anonymous_client
    ):
        User.objects.create_user(username="admin", password=SESSION_PASSWORD)

        response = anonymous_client.login("admin", SESSION_PASSWORD)

        assert error(response)[:2] == (401, "invalid_credentials")

    def test_spaces_around_the_password_are_dropped(self, anonymous_client, email_user):
        assert (
            anonymous_client.login(password=f"  {SESSION_PASSWORD} ").status_code == 201
        )
        assert anonymous_client.login(password="   ").status_code == 401

    @pytest.mark.parametrize(
        "attributes",
        [
            {"password": SESSION_PASSWORD},
            {"username": SESSION_USERNAME},
            {"username": "", "password": SESSION_PASSWORD},
            {"username": SESSION_USERNAME, "password": ""},
            {"username": 7, "password": SESSION_PASSWORD},
            {"username": SESSION_USERNAME, "password": ["a"]},
            {},
        ],
    )
    def test_a_missing_or_blank_field_is_a_400(
        self, anonymous_client, email_user, attributes
    ):
        anonymous_client.fetch_csrf_cookie()

        response = anonymous_client.send(
            "post", LOGIN, {"data": {"type": "sessions", "attributes": attributes}}
        )

        assert response.status_code == 400
        assert body(response)["errors"][0]["code"] == "validation_error"

    def test_a_field_error_names_the_field_and_its_text(
        self, anonymous_client, email_user
    ):
        anonymous_client.fetch_csrf_cookie()

        response = anonymous_client.send(
            "post",
            LOGIN,
            {"data": {"type": "sessions", "attributes": {"password": "x"}}},
        )

        assert body(response)["errors"] == [
            {
                "status": "400",
                "code": "validation_error",
                "detail": "This field is required.",
                "source": {"pointer": "/data/attributes/username"},
            }
        ]

    @pytest.mark.parametrize(
        "data",
        [
            {"type": "logins", "attributes": {}},
            {"type": "sessions", "id": "abc", "attributes": {}},
            {
                "type": "sessions",
                "attributes": {},
                "relationships": {"user": {"data": None}},
            },
        ],
    )
    def test_another_type_or_an_unknown_member_is_a_400(
        self, anonymous_client, email_user, data
    ):
        anonymous_client.fetch_csrf_cookie()
        data["attributes"] = {
            "username": SESSION_USERNAME,
            "password": SESSION_PASSWORD,
        }

        response = anonymous_client.send("post", LOGIN, {"data": data})

        assert response.status_code == 400
        assert body(response)["errors"][0]["code"] == "validation_error"

    def test_an_unknown_attribute_is_a_400(self, anonymous_client, email_user):
        anonymous_client.fetch_csrf_cookie()

        response = anonymous_client.send(
            "post",
            LOGIN,
            {
                "data": {
                    "type": "sessions",
                    "attributes": {
                        "username": SESSION_USERNAME,
                        "password": SESSION_PASSWORD,
                        "remember": True,
                    },
                }
            },
        )

        assert response.status_code == 400

    def test_a_query_is_a_400(self, anonymous_client, email_user):
        anonymous_client.fetch_csrf_cookie()

        response = anonymous_client.send(
            "post", f"{LOGIN}?page[number]=1", login_body()
        )

        assert error(response)[:2] == (400, "invalid_query_parameter")

    @pytest.mark.parametrize("method", ["get", "put", "patch", "delete"])
    def test_only_post_is_allowed(self, anonymous_client, method):
        response = anonymous_client.send(method, LOGIN)

        assert error(response)[:2] == (405, "method_not_allowed")

    def test_logging_in_again_replaces_the_old_session(
        self, session_client, email_user
    ):
        old_cookie = session_client.session_cookie

        response = session_client.login()

        assert response.status_code == 201
        assert LoginSession.objects.count() == 1
        assert session_client.session_cookie != old_cookie

    def test_a_login_over_the_cap_ends_the_least_recently_used_session(
        self, email_user
    ):
        sessions = [
            start_session(email_user, used_ago=timedelta(minutes=age))
            for age in range(MAX_LIVE_SESSIONS, 0, -1)
        ]
        oldest_cookie, newer_cookie = sessions[0][0], sessions[1][0]
        newest = SessionClient()

        assert newest.login().status_code == 201

        assert LoginSession.objects.filter(user=email_user).count() == MAX_LIVE_SESSIONS
        assert browser_with(oldest_cookie).send("get", SESSIONS).status_code == 401
        assert browser_with(newer_cookie).send("get", SESSIONS).status_code == 200
        assert body(newest.send("get", SESSIONS))["meta"]["pagination"]["count"] == 20

    def test_another_users_sessions_do_not_count_toward_the_cap(self, email_user):
        stranger = other_user()
        for _ in range(MAX_LIVE_SESSIONS):
            start_session(stranger)

        assert SessionClient().login().status_code == 201

        assert LoginSession.objects.filter(user=stranger).count() == MAX_LIVE_SESSIONS

    def test_login_leaves_a_pending_frame_pending(self, anonymous_client, email_user):
        frame, credential = FrameService().register("Test Browser", "10.0.0.5")
        anonymous_client.cookies[COOKIE_NAME] = credential

        response = anonymous_client.login()

        assert response.status_code == 201
        assert Frame.objects.count() == 1
        assert frame.current_state.state == FrameState.STATE_PENDING
        assert COOKIE_NAME not in response.cookies


class TestCsrf:
    def test_login_without_the_token_header_is_refused(
        self, anonymous_client, email_user
    ):
        anonymous_client.fetch_csrf_cookie()

        response = anonymous_client.send("post", LOGIN, login_body(), token=None)

        assert error(response) == (403, "csrf_failed", TOKEN_DETAIL)

    def test_login_with_a_wrong_token_is_refused(self, anonymous_client, email_user):
        anonymous_client.fetch_csrf_cookie()

        response = anonymous_client.send("post", LOGIN, login_body(), token="x" * 64)

        assert error(response) == (403, "csrf_failed", TOKEN_DETAIL)

    def test_login_with_no_csrf_cookie_is_refused(self, anonymous_client, email_user):
        response = anonymous_client.send("post", LOGIN, login_body(), token="x" * 64)

        assert error(response) == (403, "csrf_failed", TOKEN_DETAIL)

    def test_a_refused_login_creates_no_session(self, anonymous_client, email_user):
        anonymous_client.fetch_csrf_cookie()

        anonymous_client.send("post", LOGIN, login_body(), token=None)

        assert LoginSession.objects.count() == 0

    def test_a_wrong_origin_names_the_address(self, anonymous_client, email_user):
        anonymous_client.fetch_csrf_cookie()

        response = anonymous_client.send(
            "post", LOGIN, login_body(), HTTP_ORIGIN="http://192.168.1.77:9999"
        )

        assert error(response) == (403, "csrf_failed", ADDRESS_DETAIL)

    def test_a_wrong_origin_decides_the_detail_even_with_no_token(
        self, anonymous_client, email_user
    ):
        response = anonymous_client.send(
            "post",
            LOGIN,
            login_body(),
            token=None,
            HTTP_ORIGIN="http://192.168.1.77:9999",
        )

        assert error(response) == (403, "csrf_failed", ADDRESS_DETAIL)

    def test_the_configured_address_is_allowed(self, anonymous_client, email_user):
        anonymous_client.fetch_csrf_cookie()

        response = anonymous_client.send(
            "post", LOGIN, login_body(), HTTP_ORIGIN=settings.SMPL_FRM_ORIGIN
        )

        assert response.status_code == 201

    def test_a_missing_origin_is_allowed(self, anonymous_client, email_user):
        anonymous_client.fetch_csrf_cookie()

        assert anonymous_client.send("post", LOGIN, login_body()).status_code == 201

    def test_the_origin_follows_the_address_setting(self, anonymous_client, email_user):
        anonymous_client.fetch_csrf_cookie()
        new_address = "https://frame.example.com"

        with override_settings(
            SMPL_FRM_ORIGIN=new_address, CSRF_TRUSTED_ORIGINS=[new_address]
        ):
            refused = anonymous_client.send(
                "post", LOGIN, login_body(), HTTP_ORIGIN="http://localhost:8321"
            )
            allowed = anonymous_client.send(
                "post", LOGIN, login_body(), HTTP_ORIGIN=new_address
            )

        assert error(refused) == (403, "csrf_failed", ADDRESS_DETAIL)
        assert allowed.status_code == 201

    def test_logout_without_the_token_keeps_the_session(self, session_client):
        response = session_client.send("post", LOGOUT, token=None)

        assert error(response) == (403, "csrf_failed", TOKEN_DETAIL)
        assert LoginSession.objects.count() == 1

    def test_revoke_without_the_token_keeps_the_session(self, session_client):
        row = LoginSession.objects.get()

        response = session_client.send(
            "delete", f"{SESSIONS}/{row.external_id}", token=None
        )

        assert error(response)[:2] == (403, "csrf_failed")
        assert LoginSession.objects.count() == 1

    def test_a_missing_session_is_a_401_before_the_csrf_check(self, anonymous_client):
        response = anonymous_client.send("post", LOGOUT, token=None)

        assert response.status_code == 401

    def test_reads_need_no_token(self, session_client):
        assert session_client.get(SESSIONS, HTTP_ACCEPT=JSONAPI).status_code == 200


class TestLogout:
    def test_ends_the_session_and_clears_the_cookie(self, session_client):
        old_cookie = session_client.session_cookie

        response = session_client.send("post", LOGOUT)

        assert response.status_code == 204
        assert response.content == b""
        assert response["Cache-Control"] == "no-store"
        cleared = response.cookies["smplfrm_session"]
        assert cleared.value == ""
        assert cleared["max-age"] == 0
        # The CSRF cookie is left as it is.
        assert "smplfrm_csrf" not in response.cookies
        assert LoginSession.objects.count() == 0
        session_client.cookies["smplfrm_session"] = old_cookie
        assert session_client.send("get", SESSIONS).status_code == 401

    def test_with_no_session_the_answer_is_401_and_shows_the_login_form(
        self, anonymous_client, email_user
    ):
        make_admin(email_user)
        anonymous_client.fetch_csrf_cookie()

        response = anonymous_client.send("post", LOGOUT)

        assert error(response) == (
            401,
            "authentication_required",
            "Authentication Required",
        )

    def test_a_body_is_a_400(self, session_client):
        response = session_client.send("post", LOGOUT, {"data": {"type": "sessions"}})

        assert error(response) == (
            400,
            "validation_error",
            "This route takes no request body.",
        )
        assert LoginSession.objects.count() == 1

    def test_a_query_is_a_400(self, session_client):
        response = session_client.send("post", f"{LOGOUT}?x=1")

        assert error(response)[:2] == (400, "invalid_query_parameter")

    @pytest.mark.parametrize("method", ["get", "put", "patch", "delete"])
    def test_only_post_is_allowed(self, session_client, method):
        assert session_client.send(method, LOGOUT).status_code == 405


class TestSessionsList:
    def test_lists_only_the_callers_own_live_sessions(self, session_client, email_user):
        stranger = other_user()
        start_session(stranger)
        start_session(email_user)

        response = session_client.send("get", SESSIONS)

        assert response.status_code == 200
        assert response["Cache-Control"] == "no-store"
        document = body(response)
        assert len(document["data"]) == 2
        for row in document["data"]:
            assert row["type"] == "sessions"
            assert set(row["attributes"]) == {
                "created",
                "last_seen",
                "user_agent",
                "ip",
            }
        assert document["meta"]["pagination"] == {"page": 1, "pages": 1, "count": 2}
        assert document["links"]["next"] is None

    def test_no_row_carries_a_credential_or_an_own_marker(self, session_client):
        raw = session_client.send("get", SESSIONS).content.decode()
        row = LoginSession.objects.get()

        assert session_client.session_cookie not in raw
        assert session_client.csrf_token not in raw
        assert row.token_hash not in raw
        assert '"own"' not in raw
        assert "owner@example.com" not in raw

    def test_the_callers_own_session_comes_first_then_newest_use(
        self, session_client, email_user
    ):
        # The caller's own row is the oldest, yet it still comes first.
        LoginSession.objects.update(last_seen=timezone.now() - timedelta(days=3))
        own = LoginSession.objects.get()
        others = [
            start_session(email_user, used_ago=timedelta(minutes=age))[1]
            for age in (3, 1, 2)
        ]

        response = session_client.send("get", SESSIONS)

        ids = [row["id"] for row in body(response)["data"]]
        newest_first = sorted(others, key=lambda row: row.last_seen, reverse=True)
        assert ids == [own.external_id] + [row.external_id for row in newest_first]

    def test_equal_last_use_is_ordered_by_id(self, session_client, email_user):
        same = timezone.now() - timedelta(hours=1)
        rows = [start_session(email_user)[1] for _ in range(3)]
        LoginSession.objects.filter(pk__in=[r.pk for r in rows]).update(last_seen=same)

        ids = [r["id"] for r in body(session_client.send("get", SESSIONS))["data"]]

        assert ids[1:] == sorted(r.external_id for r in rows)

    def test_pages_hold_five_rows(self, session_client, email_user):
        for _ in range(6):
            start_session(email_user)

        first = body(session_client.send("get", SESSIONS))
        second = body(session_client.send("get", f"{SESSIONS}?page[number]=2"))

        assert len(first["data"]) == 5
        assert len(second["data"]) == 2
        assert first["meta"]["pagination"] == {"page": 1, "pages": 2, "count": 7}
        assert unquote(first["links"]["next"]).endswith(
            "/api/v1/sessions?page[number]=2"
        )

    @pytest.mark.parametrize(
        "query",
        ["filter[user]=x", "sort=created", "include=user", "page[size]=50", "x=1"],
    )
    def test_filters_sorting_and_other_parameters_are_refused(
        self, session_client, query
    ):
        response = session_client.send("get", f"{SESSIONS}?{query}")

        assert error(response)[:2] == (400, "invalid_query_parameter")

    def test_a_session_idle_for_a_week_is_not_listed_or_accepted(self, session_client):
        LoginSession.objects.update(
            last_seen=timezone.now() - timedelta(days=7, seconds=1)
        )

        response = session_client.send("get", SESSIONS)

        assert response.status_code == 401

    def test_a_session_past_its_end_is_not_accepted(self, session_client):
        LoginSession.objects.update(expires_at=timezone.now() - timedelta(seconds=1))

        assert session_client.send("get", SESSIONS).status_code == 401

    def test_a_switched_off_account_loses_its_sessions(
        self, session_client, email_user
    ):
        User.objects.filter(pk=email_user.pk).update(is_active=False)

        assert session_client.send("get", SESSIONS).status_code == 401

    def test_other_methods_on_the_collection_are_405(self, session_client):
        for method in ("post", "put", "patch", "delete"):
            response = session_client.send(method, SESSIONS)
            assert response.status_code == 405, method


class TestProbe:
    """With no session the list answers 401: it is how a page learns to log in."""

    def test_no_account_with_the_admin_role_means_setup_is_needed(
        self, anonymous_client, email_user
    ):
        response = anonymous_client.fetch_csrf_cookie()

        assert error(response) == (
            401,
            "setup_required",
            "No account exists yet. Create the first account with the setup code "
            "from the server log.",
        )

    def test_an_administrator_without_a_usable_password_does_not_count(
        self, anonymous_client, email_user
    ):
        make_admin(email_user)
        email_user.set_unusable_password()
        email_user.save()

        response = anonymous_client.fetch_csrf_cookie()

        assert error(response)[1] == "setup_required"

    def test_an_administrator_who_is_switched_off_does_not_count(
        self, anonymous_client, email_user
    ):
        make_admin(email_user)
        User.objects.filter(pk=email_user.pk).update(is_active=False)

        response = anonymous_client.fetch_csrf_cookie()

        assert error(response)[1] == "setup_required"

    def test_with_an_administrator_the_login_form_is_needed(
        self, anonymous_client, email_user
    ):
        make_admin(email_user)

        response = anonymous_client.fetch_csrf_cookie()

        assert error(response) == (
            401,
            "authentication_required",
            "Authentication Required",
        )

    def test_both_401s_carry_the_login_hint_headers_and_the_csrf_cookie(
        self, anonymous_client, email_user
    ):
        for admin in (False, True):
            if admin:
                make_admin(email_user)
            client = SessionClient()

            response = client.fetch_csrf_cookie()

            assert response.status_code == 401
            assert response["WWW-Authenticate"] == UNAUTHENTICATED
            assert response["Cache-Control"] == "no-store"
            assert response["Content-Type"].startswith(JSONAPI)
            assert response.cookies["smplfrm_csrf"].value
            # A script can log in with only what this answer gave it.
            assert client.login().status_code == 201
            assert "smplfrm_csrf" in client.cookies

    @pytest.mark.parametrize("state", ["pending", "active", "blocked"])
    def test_a_frame_cookie_does_not_change_the_answer(
        self, anonymous_client, email_user, state
    ):
        make_admin(email_user)
        frame, credential = FrameService().register("Test Browser", "10.0.0.5")
        FrameState.objects.filter(frame=frame).update(state=state)
        anonymous_client.cookies[COOKIE_NAME] = credential

        response = anonymous_client.fetch_csrf_cookie()

        assert error(response)[:2] == (401, "authentication_required")

    def test_an_unknown_session_cookie_is_cleared(self, anonymous_client):
        anonymous_client.cookies["smplfrm_session"] = "x" * 43

        response = anonymous_client.fetch_csrf_cookie()

        assert response.status_code == 401
        cleared = response.cookies["smplfrm_session"]
        assert cleared.value == ""
        assert cleared["max-age"] == 0

    def test_an_expired_session_cookie_is_cleared(self, session_client):
        LoginSession.objects.update(expires_at=timezone.now() - timedelta(seconds=1))

        response = session_client.send("get", SESSIONS)

        assert response.status_code == 401
        assert response.cookies["smplfrm_session"]["max-age"] == 0

    def test_a_403_sets_no_csrf_cookie(self, session_client):
        session_client.send("get", SESSIONS)
        response = session_client.send("delete", f"{SESSIONS}/unknownid123456x")

        assert response.status_code == 403
        assert "smplfrm_csrf" not in response.cookies

    def test_the_database_failing_answers_503_not_401(self, anonymous_client):
        with mock.patch(
            "smplfrm.session_access.UserService.admin_exists",
            side_effect=DatabaseError("down"),
        ):
            response = anonymous_client.fetch_csrf_cookie()

        assert error(response) == (
            503,
            "service_unavailable",
            "The server cannot check this request right now. Try again later.",
        )

    def test_a_login_that_cannot_be_checked_answers_503(
        self, anonymous_client, email_user
    ):
        anonymous_client.fetch_csrf_cookie()

        with mock.patch(
            "smplfrm.services.user_service.authenticate",
            side_effect=DatabaseError("down"),
        ):
            response = anonymous_client.send("post", LOGIN, login_body())

        assert error(response)[:2] == (503, "service_unavailable")
        assert LoginSession.objects.count() == 0

    def test_a_session_lookup_failing_answers_503(self, session_client):
        with mock.patch(
            "smplfrm.services.session_service.SessionService.find",
            side_effect=DatabaseError("down"),
        ):
            response = session_client.send("get", SESSIONS)

        assert error(response)[:2] == (503, "service_unavailable")


class TestSessionsAreEndedThroughTheService:
    @staticmethod
    def watch_delete():
        """Calls the real `delete` and records the id of each session it ended."""
        ended = []
        real_delete = SessionService.delete

        def delete(self, ext_id):
            ended.append(ext_id)
            real_delete(self, ext_id)

        return ended, mock.patch.object(SessionService, "delete", delete)

    def test_logout_ends_the_session_through_the_service(self, session_client):
        row = LoginSession.objects.get()
        ended, patch = self.watch_delete()

        with patch:
            response = session_client.send("post", LOGOUT)

        assert response.status_code == 204
        assert ended == [row.external_id]

    def test_revoking_a_session_ends_it_through_the_service(
        self, session_client, email_user
    ):
        _, row = start_session(email_user)
        ended, patch = self.watch_delete()

        with patch:
            response = session_client.send("delete", f"{SESSIONS}/{row.external_id}")

        assert response.status_code == 204
        assert ended == [row.external_id]


class TestEndingASession:
    def make_second_session(self):
        second = SessionClient()
        assert second.login().status_code == 201
        return second, LoginSession.objects.order_by("-pk").first()

    def test_ending_another_session_of_the_caller(self, session_client):
        second, row = self.make_second_session()

        response = session_client.send("delete", f"{SESSIONS}/{row.external_id}")

        assert response.status_code == 204
        assert response.content == b""
        assert "smplfrm_session" not in response.cookies
        assert not LoginSession.objects.filter(pk=row.pk).exists()
        assert second.send("get", SESSIONS).status_code == 401
        assert session_client.send("get", SESSIONS).status_code == 200

    def test_ending_the_callers_own_session_is_a_logout(self, session_client):
        row = LoginSession.objects.get()

        response = session_client.send("delete", f"{SESSIONS}/{row.external_id}")

        assert response.status_code == 204
        assert response.cookies["smplfrm_session"]["max-age"] == 0
        assert LoginSession.objects.count() == 0

    def test_an_unknown_id_and_another_users_session_are_the_same_403(
        self, session_client
    ):
        stranger_client = SessionClient()
        stranger = other_user()
        stranger_client.login(stranger.username)
        theirs = LoginSession.objects.get(user=stranger)

        unknown = session_client.send("delete", f"{SESSIONS}/doesnotexist1234")
        foreign = session_client.send("delete", f"{SESSIONS}/{theirs.external_id}")

        assert error(unknown) == (403, "forbidden", "Access denied")
        assert unknown.content == foreign.content
        assert LoginSession.objects.filter(pk=theirs.pk).exists()

    def test_a_second_call_with_the_same_id_is_a_403(self, session_client):
        _, row = self.make_second_session()
        url = f"{SESSIONS}/{row.external_id}"

        assert session_client.send("delete", url).status_code == 204
        assert session_client.send("delete", url).status_code == 403

    def test_a_query_is_a_400(self, session_client):
        _, row = self.make_second_session()

        response = session_client.send("delete", f"{SESSIONS}/{row.external_id}?x=1")

        assert error(response)[:2] == (400, "invalid_query_parameter")
        assert LoginSession.objects.filter(pk=row.pk).exists()

    def test_with_no_session_the_answer_is_401(self, anonymous_client, email_user):
        anonymous_client.fetch_csrf_cookie()

        response = anonymous_client.send("delete", f"{SESSIONS}/doesnotexist1234")

        assert response.status_code == 401

    @pytest.mark.parametrize("method", ["get", "put", "patch", "post"])
    def test_other_methods_on_one_session_are_405(self, session_client, method):
        row = LoginSession.objects.get()

        response = session_client.send(method, f"{SESSIONS}/{row.external_id}")

        assert response.status_code == 405
        assert LoginSession.objects.filter(pk=row.pk).exists()


class TestThrottle:
    def test_a_throttled_answer_has_the_plain_text_and_retry_after(
        self, anonymous_client
    ):
        rates = {
            **settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"],
            "global_anon": "1/minute",
        }
        anonymous_client.fetch_csrf_cookie()
        with override_settings(
            REST_FRAMEWORK={**settings.REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": rates}
        ):
            first = anonymous_client.login("nobody@example.com", "x")
            second = anonymous_client.login("nobody@example.com", "x")

        assert first.status_code == 401
        assert error(second) == (429, "rate_limited", "Request was throttled.")
        assert int(second["Retry-After"]) > 0


class TestMediaTypes:
    def test_a_body_in_another_media_type_is_a_415_before_the_token_check(
        self, anonymous_client
    ):
        response = anonymous_client.post(
            LOGIN,
            data="username=a",
            content_type="application/x-www-form-urlencoded",
            HTTP_ACCEPT=JSONAPI,
        )

        assert error(response)[:2] == (415, "unsupported_media_type")

    def test_an_accept_header_for_another_type_is_a_406(self, anonymous_client):
        response = anonymous_client.get(SESSIONS, HTTP_ACCEPT="text/html")

        assert error(response)[:2] == (406, "not_acceptable")
