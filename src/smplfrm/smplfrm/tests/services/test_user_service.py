"""The user service: users by public id, who may log in, password checks."""

import pytest
from accounts.models import User
from django.contrib.auth.models import Group

from smplfrm.services.base_service import BaseService
from smplfrm.services.user_service import UserService

pytestmark = pytest.mark.django_db

PASSWORD = "correct horse battery staple"


@pytest.fixture
def service():
    return UserService()


def make_admin(user):
    user.groups.add(Group.objects.get_or_create(name="admin")[0])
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
