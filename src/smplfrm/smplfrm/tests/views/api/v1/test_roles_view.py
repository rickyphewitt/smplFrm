"""Roles: list them and read one. Only an administrator may ask."""

import json

import pytest
from accounts.models import Role, User
from django.contrib.auth.models import Group

from smplfrm.services.role_service import RoleService
from smplfrm.tests.session_client import SessionClient

pytestmark = pytest.mark.django_db

ACCEPT = {"HTTP_ACCEPT": "application/vnd.api+json"}


@pytest.fixture(autouse=True)
def _fast_password_hashing(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def admin_role():
    return RoleService().create({"name": "admin"})


@pytest.fixture
def admin_browser(admin_role):
    user = User.objects.create_user(username="boss@example.com", password="x" * 14)
    user.groups.add(admin_role.group)
    client = SessionClient()
    assert client.login("boss@example.com", "x" * 14).status_code == 201
    return client


def error(response):
    errors = json.loads(response.content)["errors"]
    return response.status_code, errors[0]["code"]


class TestRead:
    def test_an_administrator_lists_the_roles(self, admin_browser, admin_role):
        response = admin_browser.get("/api/v1/roles", **ACCEPT)

        assert response.status_code == 200
        body = json.loads(response.content)
        assert body["data"] == [
            {
                "type": "roles",
                "id": admin_role.external_id,
                "attributes": {"name": "admin"},
            }
        ]
        assert "pagination" in body["meta"]
        assert response["Cache-Control"] == "no-store"

    def test_the_id_is_sixteen_characters_and_not_the_name(self, admin_role):
        assert len(admin_role.external_id) == 16
        assert admin_role.external_id != "admin"

    def test_an_administrator_reads_one_role(self, admin_browser, admin_role):
        response = admin_browser.get(
            f"/api/v1/roles/{admin_role.external_id}", **ACCEPT
        )

        assert response.status_code == 200
        assert json.loads(response.content)["data"]["attributes"] == {"name": "admin"}

    def test_the_id_in_a_user_is_the_id_of_the_role_route(
        self, admin_browser, admin_role
    ):
        user = User.objects.get(username="boss@example.com")

        body = json.loads(
            admin_browser.get(f"/api/v1/users/{user.external_id}", **ACCEPT).content
        )

        linked = body["data"]["relationships"]["roles"]["data"][0]
        assert linked == {"type": "roles", "id": admin_role.external_id}
        assert (
            admin_browser.get(f"/api/v1/roles/{linked['id']}", **ACCEPT).status_code
            == 200
        )

    def test_an_unknown_id_and_the_group_name_are_forbidden(self, admin_browser):
        for ident in ["NoSuchRole1234567", "admin"]:
            response = admin_browser.get(f"/api/v1/roles/{ident}", **ACCEPT)
            assert error(response) == (403, "forbidden"), ident

    def test_a_group_that_is_not_a_role_is_not_listed_or_readable(self, admin_browser):
        stray = Group.objects.create(name="visitors")
        row = Role.objects.create(group=stray)

        listed = json.loads(admin_browser.get("/api/v1/roles", **ACCEPT).content)

        assert [r["attributes"]["name"] for r in listed["data"]] == ["admin"]
        response = admin_browser.get(f"/api/v1/roles/{row.external_id}", **ACCEPT)
        assert error(response) == (403, "forbidden")


class TestWhoMayRead:
    def test_a_user_without_the_admin_role_is_forbidden(self, email_user, admin_role):
        client = SessionClient()
        client.login()

        for url in ["/api/v1/roles", f"/api/v1/roles/{admin_role.external_id}"]:
            assert error(client.get(url, **ACCEPT)) == (403, "forbidden")

    def test_no_login_is_a_401(self, admin_role):
        client = SessionClient()

        for url in ["/api/v1/roles", f"/api/v1/roles/{admin_role.external_id}"]:
            assert error(client.get(url, **ACCEPT)) == (401, "setup_required")

    def test_no_login_once_an_administrator_exists_says_to_log_in(self, admin_browser):
        client = SessionClient()

        response = client.get("/api/v1/roles", **ACCEPT)

        assert error(response) == (401, "authentication_required")


class TestShape:
    @pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
    def test_roles_cannot_be_made_changed_or_removed(
        self, admin_browser, admin_role, method
    ):
        for url in ["/api/v1/roles", f"/api/v1/roles/{admin_role.external_id}"]:
            assert error(admin_browser.send(method, url)) == (
                405,
                "method_not_allowed",
            )

    def test_the_list_takes_a_page_number_and_nothing_else(self, admin_browser):
        assert (
            admin_browser.get("/api/v1/roles?page[number]=1", **ACCEPT).status_code
            == 200
        )
        for query in ["sort=name", "include=x", "filter[name]=admin", "x=1"]:
            response = admin_browser.get(f"/api/v1/roles?{query}", **ACCEPT)
            assert error(response) == (400, "invalid_query_parameter"), query


class TestRoleService:
    def test_a_role_is_made_with_its_group_once(self):
        first = RoleService().create({"name": "admin"})
        second = RoleService().create({"name": "admin"})

        assert first.pk == second.pk
        assert Group.objects.filter(name="admin").count() == 1
        assert first.group.name == "admin"

    def test_an_existing_group_gets_its_role_row(self):
        Role.objects.all().delete()
        group = Group.objects.get_or_create(name="admin")[0]

        role = RoleService().create({"name": "admin"})

        assert role.group_id == group.pk

    def test_a_name_that_is_not_a_role_is_refused(self):
        with pytest.raises(ValueError):
            RoleService().create({"name": "visitors"})

    def test_roles_are_not_removed(self, admin_role):
        with pytest.raises(NotImplementedError):
            RoleService().delete(admin_role.external_id)
        with pytest.raises(NotImplementedError):
            RoleService().destroy(admin_role.external_id)

    def test_each_role_has_its_own_id(self):
        ids = {
            Role.objects.get_or_create(group=Group.objects.create(name=n))[
                0
            ].external_id
            for n in "abc"
        }

        assert len(ids) == 3
