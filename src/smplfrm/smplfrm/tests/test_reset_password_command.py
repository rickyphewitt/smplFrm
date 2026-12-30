"""The host command that sets a password: python manage.py reset_password."""

import io
from unittest import mock

import pytest
from accounts.models import User
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError

from smplfrm import login_lock
from smplfrm.models import LoginSession, SetupCode, SetupGrant
from smplfrm.services.session_service import SessionService
from smplfrm.services.setup_service import SetupService
from smplfrm.services.user_service import UserService
from smplfrm.tests.session_client import SessionClient

pytestmark = pytest.mark.django_db

OLD = "the old passphrase is long"
NEW = "a brand new passphrase here"
FIXED = (
    "This password is not allowed. Use 12 to 256 characters and avoid common "
    "or numeric passwords."
)


@pytest.fixture(autouse=True)
def _fast_password_hashing(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def user():
    return User.objects.create_user(username="owner@example.com", password=OLD)


def run(username, *passwords):
    """Runs the command with the given answers to the two prompts."""
    out, err = io.StringIO(), io.StringIO()
    with mock.patch(
        "smplfrm.management.commands.reset_password.getpass", side_effect=passwords
    ):
        call_command("reset_password", username, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


def sessions_of(user):
    return LoginSession.objects.filter(user=user).count()


def start_sessions(user, count=2):
    for _ in range(count):
        SessionService().create({"user": user, "ip": "10.0.0.1", "user_agent": "x"})


class TestSetsThePassword:
    def test_the_new_password_works_and_the_old_one_does_not(self, user):
        out, _ = run(user.username, NEW, NEW)

        user.refresh_from_db()
        assert user.check_password(NEW)
        assert not user.check_password(OLD)
        assert user.username in out
        client = SessionClient()
        assert client.login(user.username, NEW).status_code == 201

    def test_every_session_of_the_user_ends_and_others_stay(self, user):
        other = User.objects.create_user(username="two@example.com", password=OLD)
        start_sessions(user)
        start_sessions(other)

        run(user.username, NEW, NEW)

        assert sessions_of(user) == 0
        assert sessions_of(other) == 2

    def test_a_username_typed_with_other_capitals_works(self, user):
        run("Owner@EXAMPLE.com", NEW, NEW)

        user.refresh_from_db()
        assert user.check_password(NEW)

    def test_spaces_around_the_passwords_are_dropped_before_the_compare(self, user):
        run(user.username, f" {NEW}", f"{NEW} ")

        user.refresh_from_db()
        assert user.check_password(NEW)

    def test_a_name_that_is_not_an_email_address_can_be_reset(self):
        plain = User.objects.create_user(username="plainname", password=OLD)

        run("plainname", NEW, NEW)

        plain.refresh_from_db()
        assert plain.check_password(NEW)

    def test_no_password_or_hash_is_printed(self, user):
        out, err = run(user.username, NEW, NEW)

        user.refresh_from_db()
        for text in (out, err):
            assert NEW not in text
            assert user.password not in text

    def test_the_password_prompts_do_not_echo(self, user):
        with mock.patch(
            "smplfrm.management.commands.reset_password.getpass",
            side_effect=[NEW, NEW],
        ) as prompt:
            call_command("reset_password", user.username, stdout=io.StringIO())

        assert prompt.call_count == 2

    def test_the_lock_of_the_name_is_lifted(self, user):
        for _ in range(5):
            login_lock.record_failure(user.username)
        assert login_lock.seconds_left(user.username) > 0

        run(user.username, NEW, NEW)

        assert login_lock.seconds_left(user.username) == 0


class TestRefusals:
    def assert_unchanged(self, user):
        user.refresh_from_db()
        assert user.check_password(OLD)

    def test_an_unknown_name_stops_before_asking_for_a_password(self):
        with mock.patch("smplfrm.management.commands.reset_password.getpass") as prompt:
            with pytest.raises(CommandError, match=r"^No user with that username\.$"):
                call_command("reset_password", "nobody@example.com")

        prompt.assert_not_called()

    def test_two_matching_rows_change_nothing(self, user):
        twin = User.objects.create_user(username="OWNER@example.com", password=OLD)
        start_sessions(user)

        with mock.patch("smplfrm.management.commands.reset_password.getpass") as prompt:
            with pytest.raises(
                CommandError, match=r"^More than one user matches that username\.$"
            ):
                call_command("reset_password", "owner@example.com")

        prompt.assert_not_called()
        self.assert_unchanged(user)
        twin.refresh_from_db()
        assert twin.check_password(OLD)
        assert sessions_of(user) == 2

    def test_two_entries_that_differ_change_nothing(self, user):
        start_sessions(user)

        with pytest.raises(CommandError, match=r"^The two passwords do not match\.$"):
            run(user.username, NEW, NEW + "x")

        self.assert_unchanged(user)
        assert sessions_of(user) == 2

    @pytest.mark.parametrize(
        "weak", ["short1!", "elevenchar1", "password1234", "1234567890123", "x" * 257]
    )
    def test_a_weak_password_prints_the_fixed_text_and_changes_nothing(
        self, user, weak
    ):
        start_sessions(user)

        with pytest.raises(CommandError) as raised:
            run(user.username, weak, weak)

        assert str(raised.value) == FIXED
        self.assert_unchanged(user)
        assert sessions_of(user) == 2

    def test_the_command_exits_with_status_one_on_a_refusal(self, user):
        with pytest.raises(CommandError) as raised:
            run("nobody@example.com")

        assert raised.value.returncode == 1


class TestCacheDown:
    def test_the_database_part_is_done_and_a_warning_is_printed(self, user):
        start_sessions(user)

        with mock.patch.object(cache, "delete_many", side_effect=ConnectionError):
            out, err = run(user.username, NEW, NEW)

        user.refresh_from_db()
        assert user.check_password(NEW)
        assert sessions_of(user) == 0
        assert err.startswith("Warning:")
        assert "15 minutes" in err
        assert "lock" in err

    def test_with_the_cache_up_there_is_no_warning(self, user):
        _, err = run(user.username, NEW, NEW)

        assert err == ""


class TestUnfinishedSetup:
    """An administrator whose first-run setup never got a password."""

    @pytest.fixture
    def leftover(self):
        admin = User.objects.create_user(username="half@example.com")
        admin.groups.add(Group.objects.get_or_create(name="admin")[0])
        SetupService().make_code()
        grant = SetupService().create({})
        grant.user = admin
        grant.save()
        start_sessions(admin, 1)
        return admin

    def test_the_stored_code_the_grant_and_the_sessions_are_gone(self, leftover):
        assert not UserService.admin_exists()

        run(leftover.username, NEW, NEW)

        leftover.refresh_from_db()
        assert leftover.check_password(NEW)
        assert not SetupCode.objects.exists()
        assert not SetupGrant.objects.exists()
        assert sessions_of(leftover) == 0
        assert UserService.admin_exists()

    def test_with_no_setup_state_it_still_works_and_does_nothing_extra(self):
        admin = User.objects.create_user(username="half@example.com")
        admin.groups.add(Group.objects.get_or_create(name="admin")[0])

        run(admin.username, NEW, NEW)

        admin.refresh_from_db()
        assert admin.check_password(NEW)

    def test_a_user_with_a_password_leaves_the_setup_state_alone(self, user):
        SetupService().make_code()
        SetupService().create({})

        run(user.username, NEW, NEW)

        assert SetupCode.objects.exists()
        assert SetupGrant.objects.exists()

    def test_the_cleanup_is_part_of_the_same_step_as_the_password(self, leftover):
        with mock.patch.object(
            SetupService, "finish", side_effect=RuntimeError("stop")
        ):
            with pytest.raises(RuntimeError):
                run(leftover.username, NEW, NEW)

        leftover.refresh_from_db()
        assert not leftover.has_usable_password()
        assert sessions_of(leftover) == 1
