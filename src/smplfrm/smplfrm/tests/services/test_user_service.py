"""The user service: users by public id, who may log in, password checks."""

from unittest import mock

import pytest
from accounts.models import Role, User

from smplfrm.services.role_service import RoleService
from smplfrm.jsonapi.exceptions import PasswordInvalidError, UsernameInvalidError
from smplfrm.models import SetupGrant
from smplfrm.services.base_service import BaseService
from smplfrm.services.setup_service import SetupService
from smplfrm.services.user_service import UserService

pytestmark = pytest.mark.django_db

PASSWORD = "correct horse battery staple"


@pytest.fixture
def service():
    return UserService()


def make_admin(user):
    user.roles.add(RoleService().create({"name": "admin"}))
    return user


def test_follows_the_service_pattern(service):
    assert isinstance(service, BaseService)
    assert UserService.__abstractmethods__ == frozenset()


class TestUserModel:
    def test_has_a_public_id_of_16_characters(self, service):
        user = service.create({"username": "owner@example.com"})

        assert len(user.external_id) == 16

    def test_two_users_never_share_a_public_id(self, service):
        first = service.create({"username": "one@example.com"})
        second = service.create({"username": "two@example.com"})

        assert first.external_id != second.external_id

    def test_is_the_project_user_model(self):
        from django.contrib.auth import get_user_model

        assert get_user_model() is User
        assert User._meta.label == "accounts.User"


class TestCrud:
    def test_create_lower_cases_the_name_and_sets_the_password(self, service):
        user = service.create({"username": "Owner@Example.com", "password": PASSWORD})

        assert user.username == "owner@example.com"
        assert user.check_password(PASSWORD)

    def test_create_without_a_password_makes_an_account_that_cannot_log_in(
        self, service
    ):
        user = service.create({"username": "owner@example.com"})

        assert not user.has_usable_password()

    def test_read_finds_a_user_by_public_id(self, service):
        user = service.create({"username": "owner@example.com"})

        assert service.read(user.external_id).pk == user.pk

    def test_read_of_an_unknown_id_raises(self, service):
        with pytest.raises(User.DoesNotExist):
            service.read("doesnotexist1234")

    def test_list_holds_live_users_by_name(self, service):
        service.create({"username": "b@example.com"})
        service.create({"username": "a@example.com"})
        gone = service.create({"username": "c@example.com"})
        service.delete(gone.external_id)

        assert [u.username for u in service.list()] == [
            "a@example.com",
            "b@example.com",
        ]

    def test_update_saves_the_user(self, service):
        user = service.create({"username": "owner@example.com"})
        user.first_name = "Owner"

        service.update(user)

        assert User.objects.get(pk=user.pk).first_name == "Owner"

    def test_delete_switches_the_account_off_and_keeps_the_row(self, service):
        user = service.create({"username": "owner@example.com", "password": PASSWORD})

        service.delete(user.external_id)

        stored = User.objects.get(pk=user.pk)
        assert stored.deleted and not stored.is_active
        assert service.check_credentials("owner@example.com", PASSWORD) is None
        with pytest.raises(User.DoesNotExist):
            service.read(user.external_id)

    def test_destroy_removes_the_row_and_its_sessions(self, service):
        from smplfrm.models import LoginSession
        from smplfrm.services.session_service import SessionService

        user = service.create({"username": "owner@example.com"})
        SessionService().create({"user": user})

        service.destroy(user.external_id)

        assert not User.objects.filter(pk=user.pk).exists()
        assert LoginSession.objects.count() == 0


class TestCanLogIn:
    def test_an_active_account_can(self, service):
        assert service.can_log_in(service.create({"username": "a@example.com"}))

    def test_a_switched_off_or_deleted_account_cannot(self, service):
        user = service.create({"username": "a@example.com"})
        user.is_active = False
        assert not service.can_log_in(user)
        user.is_active, user.deleted = True, True
        assert not service.can_log_in(user)


class TestAdminExists:
    def test_no_users_no_admin(self, service):
        assert not service.admin_exists()

    def test_a_user_outside_the_admin_group_does_not_count(self, service):
        service.create({"username": "a@example.com", "password": PASSWORD})

        assert not service.admin_exists()

    def test_an_administrator_with_a_password_counts(self, service):
        make_admin(service.create({"username": "a@example.com", "password": PASSWORD}))

        assert service.admin_exists()

    def test_an_administrator_without_a_usable_password_does_not_count(self, service):
        make_admin(service.create({"username": "a@example.com"}))

        assert not service.admin_exists()

    def test_a_switched_off_administrator_does_not_count(self, service):
        user = make_admin(
            service.create({"username": "a@example.com", "password": PASSWORD})
        )
        User.objects.filter(pk=user.pk).update(is_active=False)

        assert not service.admin_exists()

    def test_a_deleted_administrator_does_not_count(self, service):
        user = make_admin(
            service.create({"username": "a@example.com", "password": PASSWORD})
        )
        service.delete(user.external_id)

        assert not service.admin_exists()


class TestCheckCredentials:
    @pytest.fixture(autouse=True)
    def _user(self, service):
        self.user = service.create(
            {"username": "owner@example.com", "password": PASSWORD}
        )

    def test_the_right_name_and_password_give_the_user(self, service):
        assert service.check_credentials("owner@example.com", PASSWORD) == self.user

    def test_the_name_is_compared_in_lower_case(self, service):
        assert service.check_credentials("OWNER@example.com", PASSWORD) == self.user

    @pytest.mark.parametrize(
        "username, password",
        [
            ("owner@example.com", "wrong"),
            ("nobody@example.com", PASSWORD),
            ("owner@example.com", "x" * 257),
            ("a" * 140 + "@example.com", PASSWORD),
        ],
    )
    def test_everything_else_gives_none(self, service, username, password):
        assert service.check_credentials(username, password) is None

    def test_a_name_that_is_not_an_email_gives_none_even_with_the_right_password(
        self, service
    ):
        service.create({"username": "admin", "password": PASSWORD})

        assert service.check_credentials("admin", PASSWORD) is None

    def test_a_password_is_hashed_even_for_a_name_that_is_not_an_email(
        self, service, monkeypatch
    ):
        """A refusal must cost as much time as a wrong password."""
        hashed = []
        real = User.set_password
        monkeypatch.setattr(
            User,
            "set_password",
            lambda self, raw: (hashed.append(raw), real(self, raw)),
        )

        service.check_credentials("not an email", "some password")

        assert hashed == ["some password"]

    def test_a_password_over_the_limit_is_not_hashed(self, service, monkeypatch):
        hashed = []
        monkeypatch.setattr(User, "set_password", lambda self, raw: hashed.append(raw))

        service.check_credentials("owner@example.com", "x" * 257)

        assert hashed == []


class TestCheckUsername:
    def test_the_name_is_lower_cased(self):
        assert UserService.check_username("Owner@Example.COM") == "owner@example.com"

    @pytest.mark.parametrize("name", ["", "plain", "a@", "a b@example.com"])
    def test_a_name_that_is_not_an_email_address_is_refused(self, name):
        with pytest.raises(UsernameInvalidError):
            UserService.check_username(name)

    def test_a_name_longer_than_the_column_is_refused(self):
        with pytest.raises(UsernameInvalidError):
            UserService.check_username("a" * 140 + "@example.com")


class TestCheckNewPassword:
    @pytest.mark.parametrize(
        "password",
        ["short", "elevenchar1", "password1234", "123456789012345", "x" * 257, ""],
    )
    def test_a_password_that_breaks_a_rule_is_refused_with_one_text(self, password):
        with pytest.raises(PasswordInvalidError) as raised:
            UserService.check_new_password(password)

        assert "12 to 256 characters" in str(raised.value.detail)

    def test_a_password_close_to_the_user_name_is_refused(self, service):
        user = service.create({"username": "ricky.owner@example.com"})

        with pytest.raises(PasswordInvalidError):
            UserService.check_new_password("ricky.owner@example.com", user)

    def test_a_good_password_passes_at_both_ends_of_the_length_rule(self):
        UserService.check_new_password("aB3$" * 3)
        UserService.check_new_password("aB3$" * 64)

    def test_a_huge_value_is_refused_before_any_validator_reads_it(self):
        with mock.patch(
            "smplfrm.services.user_service.validate_password"
        ) as validators:
            with pytest.raises(PasswordInvalidError):
                UserService.check_new_password("a" * 100_000)

        validators.assert_not_called()


class TestCreateFirstAdmin:
    @pytest.fixture
    def grant(self):
        return SetupService().create({})

    def test_the_user_has_the_admin_role_a_lower_case_name_and_no_password(
        self, service, grant
    ):
        user = service.create_first_admin("Boss@Example.com", grant)

        assert user.username == "boss@example.com"
        assert user.email == ""
        assert list(user.roles.values_list("name", flat=True)) == ["admin"]
        assert not user.has_usable_password()
        grant.refresh_from_db()
        assert grant.user_id == user.pk

    def test_an_administrator_left_without_a_password_is_replaced(self, service, grant):
        first = service.create_first_admin("one@example.com", grant)

        second = service.create_first_admin("one@example.com", grant)

        assert User.objects.count() == 1
        assert second.pk != first.pk

    def test_a_user_with_a_password_is_never_replaced(self, service, grant):
        keeper = service.create({"username": "keep@example.com", "password": PASSWORD})
        make_admin(keeper)

        with pytest.raises(UsernameInvalidError, match="already in use"):
            service.create_first_admin("KEEP@example.com", grant)

        assert User.objects.filter(pk=keeper.pk).exists()

    def test_a_refusal_undoes_the_removal_of_the_leftover(self, service, grant):
        service.create_first_admin("left@example.com", grant)
        taken = service.create({"username": "taken@example.com", "password": PASSWORD})

        with pytest.raises(UsernameInvalidError):
            service.create_first_admin("taken@example.com", grant)

        assert User.objects.filter(username="left@example.com").exists()
        assert SetupGrant.objects.get().user.username == "left@example.com"
        assert taken.pk


class TestRoles:
    def test_only_roles_in_the_list_are_read(self, service):
        user = make_admin(service.create({"username": "a@example.com"}))
        user.roles.add(Role.objects.create(name="visitors"))

        loaded = UserService.with_roles(User.objects.filter(pk=user.pk)).get()

        assert [role.name for role in loaded.roles.all()] == ["admin"]

    def test_the_admin_role_is_read_from_the_roles_of_the_user(self, service):
        user = service.create({"username": "a@example.com"})
        assert not UserService.has_admin_role(user)

        make_admin(user)

        assert UserService.has_admin_role(user)


class TestDjangoGroupsAreNotRoles:
    def test_a_django_group_named_admin_gives_no_admin_access(self, service):
        from django.contrib.auth.models import Group

        user = service.create({"username": "a@example.com", "password": PASSWORD})
        user.groups.add(Group.objects.create(name="admin"))

        assert not UserService.has_admin_role(user)
        assert not UserService.admin_exists()

    def test_the_admin_role_gives_admin_access(self, service):
        user = make_admin(
            service.create({"username": "a@example.com", "password": PASSWORD})
        )

        assert UserService.has_admin_role(user)
        assert UserService.admin_exists()


class TestFindByUsername:
    def test_it_ignores_case_and_may_find_more_than_one(self, service):
        service.create({"username": "a@example.com"})
        User.objects.create_user(username="A@example.com", password=PASSWORD)

        assert UserService.find_by_username("a@EXAMPLE.com").count() == 2
        assert UserService.find_by_username("nobody").count() == 0


class TestChangeAndResetPassword:
    NEW = "a brand new passphrase here"

    def make_session(self, user):
        from smplfrm.services.session_service import SessionService

        return SessionService().create(
            {"user": user, "ip": "10.0.0.1", "user_agent": "x"}
        )

    def test_a_change_keeps_one_session_with_a_new_cookie_and_ends_the_rest(
        self, service
    ):
        from smplfrm.models import LoginSession

        user = service.create({"username": "a@example.com", "password": PASSWORD})
        kept = self.make_session(user)
        self.make_session(user)
        old_cookie = kept.cookie_value

        new_cookie = service.change_password(user, self.NEW, kept)

        assert new_cookie != old_cookie
        assert list(LoginSession.objects.values_list("pk", flat=True)) == [kept.pk]
        user.refresh_from_db()
        assert user.check_password(self.NEW)

    def test_a_change_that_cannot_end_the_other_sessions_keeps_the_old_password(
        self, service
    ):
        from smplfrm.services.session_service import SessionService

        user = service.create({"username": "a@example.com", "password": PASSWORD})
        kept = self.make_session(user)

        with mock.patch.object(SessionService, "end_others", side_effect=RuntimeError):
            with pytest.raises(RuntimeError):
                service.change_password(user, self.NEW, kept)

        user.refresh_from_db()
        assert user.check_password(PASSWORD)

    def test_a_reset_ends_every_session_and_returns_how_many(self, service):
        user = service.create({"username": "a@example.com", "password": PASSWORD})
        self.make_session(user)
        self.make_session(user)

        assert service.reset_password(user, self.NEW) == 2
        user.refresh_from_db()
        assert user.check_password(self.NEW)

    def test_a_reset_of_an_unfinished_setup_removes_the_setup_state(self, service):
        from smplfrm.models import SetupCode, SetupGrant

        grant = SetupService().create({})
        SetupService().make_code()
        admin = service.create_first_admin("a@example.com", grant)

        service.reset_password(admin, self.NEW)

        assert not SetupCode.objects.exists()
        assert not SetupGrant.objects.exists()
