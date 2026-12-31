"""One log line for each account event, with no secret in it.

The lines let an owner see that a lock fired, that setup finished, or that a
password was changed or reset from the host. Each names the user by public id
(or ``user=unknown`` when there is no account) and never holds an email address,
a setup code, a password or a hash. A failed login is not logged.
"""

import io
import logging
from unittest import mock

import pytest
from accounts.models import User
from django.core.management import call_command

from smplfrm.models import SetupCode
from smplfrm.services.session_service import SessionService
from smplfrm.services.setup_service import SetupService
from smplfrm.tests.session_client import (
    SESSION_PASSWORD,
    SESSION_USERNAME,
    SessionClient,
    login_body,
    resource_body,
    user_link,
)
from smplfrm.tests.setup_flow import (
    PASSWORDS,
    SETUP_EMAIL,
    SETUP_PASSWORD,
    SETUPS,
    answer,
    make_first_user,
    set_first_password,
    start_setup,
)

pytestmark = pytest.mark.django_db

WRONG = "this is not the password"
NEW = "a brand new passphrase here"


@pytest.fixture(autouse=True)
def _fast_password_hashing(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def logs(caplog):
    caplog.set_level(logging.INFO)
    return caplog


def app_lines(logs):
    """The messages of this app's own loggers."""
    return [r.getMessage() for r in logs.records if r.name.startswith("smplfrm")]


def lines_about(logs, text):
    return [line for line in app_lines(logs) if text in line]


def assert_no_secret(logs, *secrets):
    everything = logs.text
    for secret in secrets:
        assert secret not in everything, "a secret reached the log"
    assert "pbkdf2" not in everything and "md5$" not in everything


def wrong_logins(client, username, times=5):
    for _ in range(times):
        client.send("post", "/api/v1/login", login_body(username, WRONG))


def test_a_login_lock_logs_the_user_id_once_and_no_secret(logs, email_user):
    client = SessionClient()
    client.fetch_csrf_cookie()

    wrong_logins(client, SESSION_USERNAME)

    found = lines_about(logs, "Login lock started")
    assert len(found) == 1
    assert f"user={email_user.external_id}" in found[0]
    assert "wrong_passwords=5" in found[0]
    assert_no_secret(logs, SESSION_USERNAME, SESSION_PASSWORD, WRONG)


def test_a_login_lock_for_a_name_with_no_account_says_unknown(logs):
    client = SessionClient()
    client.fetch_csrf_cookie()

    wrong_logins(client, "nobody@example.com")

    found = lines_about(logs, "Login lock started")
    assert len(found) == 1 and "user=unknown" in found[0]
    assert_no_secret(logs, "nobody@example.com", WRONG)


def test_a_failed_login_is_not_logged_and_no_lock_means_no_line(logs, email_user):
    client = SessionClient()
    client.fetch_csrf_cookie()

    wrong_logins(client, SESSION_USERNAME, times=4)

    assert app_lines(logs) == []


def test_a_setup_code_lock_logs_one_line_and_no_secret(logs):
    code = SetupService().make_code()
    client = SessionClient()
    client.fetch_csrf_cookie()

    for _ in range(5):
        client.send("post", SETUPS, resource_body("setups", {"setup_code": "WRONGCOD"}))

    found = lines_about(logs, "Setup code lock started")
    assert len(found) == 1
    assert "user=unknown" in found[0]
    assert_no_secret(logs, code, "WRONGCOD")


def test_finishing_setup_logs_the_user_id_and_no_secret(logs):
    client, response = start_setup()
    user = answer(make_first_user(client))["data"]
    logs.clear()

    set_first_password(client, user["id"])

    found = lines_about(logs, "Setup finished")
    assert found == [f"Setup finished: user={user['id']}"]
    assert_no_secret(logs, SETUP_EMAIL, SETUP_PASSWORD)
    assert not SetupCode.objects.exists()


def test_a_password_change_logs_the_user_id_and_how_many_sessions_ended(
    logs, session_client, email_user
):
    other = SessionClient()
    other.login()
    logs.clear()

    response = session_client.send(
        "put",
        f"{PASSWORDS}/{email_user.external_id}",
        resource_body(
            "passwords",
            {"current_password": SESSION_PASSWORD, "new_password": NEW},
            id=email_user.external_id,
            relationships=user_link(email_user.external_id),
        ),
    )

    assert response.status_code == 200
    found = lines_about(logs, "Password changed")
    assert found == [
        f"Password changed: user={email_user.external_id} other_sessions_ended=1"
    ]
    assert_no_secret(logs, SESSION_USERNAME, SESSION_PASSWORD, NEW)


def test_a_reset_from_the_host_logs_the_user_id_and_how_many_sessions_ended(
    logs, email_user
):
    for _ in range(2):
        SessionService().create(
            {"user": email_user, "ip": "10.0.0.1", "user_agent": "x"}
        )

    with mock.patch(
        "smplfrm.management.commands.reset_password.getpass", side_effect=[NEW, NEW]
    ):
        call_command("reset_password", SESSION_USERNAME, stdout=io.StringIO())

    found = lines_about(logs, "Password reset from the host")
    assert found == [
        f"Password reset from the host: user={email_user.external_id} sessions_ended=2"
    ]
    assert_no_secret(logs, SESSION_USERNAME, SESSION_PASSWORD, NEW)
    assert User.objects.get().check_password(NEW)
