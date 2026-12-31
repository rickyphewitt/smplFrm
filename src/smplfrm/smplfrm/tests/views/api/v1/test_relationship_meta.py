"""Relationship objects carry ``data`` only, never ``meta``.

The JSON:API package adds a ``meta`` count to to-many relationships; our
renderer drops it. Every list and detail route under api/v1 is found from
the URL resolver and read, so a new route is checked without being listed
here.
"""

from accounts.models import User
from django.test import TestCase
from django.urls import URLResolver, get_resolver, reverse
from rest_framework import status
from rest_framework.test import APIClient

from smplfrm.services.role_service import RoleService
from smplfrm.models import LibraryFilterRule, Task
from smplfrm.models.task import TaskType
from smplfrm.services.frame_service import FrameService
from smplfrm.services.session_service import SessionService
from smplfrm.tests.library_filter_fixtures import activate_filter, make_image

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15"


# A session's detail route only ends the session; it has no GET to read.
DETAILS_WITHOUT_READ = {"sessions-detail"}


def api_route_names():
    """Names of every JSON:API list and detail route under api/v1."""

    def walk(patterns, prefix=""):
        for pattern in patterns:
            if isinstance(pattern, URLResolver):
                yield from walk(pattern.url_patterns, prefix + str(pattern.pattern))
            else:
                yield prefix + str(pattern.pattern), pattern.name

    return sorted(
        name
        for path, name in walk(get_resolver().url_patterns)
        if path.startswith("api/v1/")
        and name
        and (name.endswith("-list") or name.endswith("-detail"))
    )


class TestRelationshipMeta(TestCase):
    def setUp(self):
        self.client = APIClient()
        make_image("framed.jpg", tags=["frame"], with_meta=True)
        self.library_filter = activate_filter("frame", "beach")
        self.frame, _ = FrameService().register(IPHONE, "10.0.0.2")
        Task.objects.create(task_type=TaskType.CLEAR_CACHE)
        # The sessions and users lists need a login, and the users list needs an
        # administrator, so this client carries the session cookie of one. Every
        # other route ignores it.
        user = User.objects.create(username="owner@example.com")
        user.roles.add(RoleService().create({"name": "admin"}))
        session = SessionService().create(
            {"user": user, "ip": "10.0.0.2", "user_agent": IPHONE}
        )
        self.client.cookies["smplfrm_session"] = session.cookie_value

    def relationships(self, document):
        data = document.get("data")
        resources = data if isinstance(data, list) else [data]
        for resource in resources:
            if isinstance(resource, dict):
                yield from (resource.get("relationships") or {}).items()

    def get(self, url):
        response = self.client.get(url, HTTP_ACCEPT="application/vnd.api+json")
        self.assertEqual(response.status_code, status.HTTP_200_OK, url)
        return response.json()

    def list_url(self, name):
        url = reverse(name)
        # The frame states list needs the frame it lists.
        if name == "frame_states-list":
            url += f"?filter[frame]={self.frame.external_id}"
        return url

    def test_a_filters_rules_have_data_and_no_meta(self):
        body = self.get(
            reverse(
                "library_filters-detail",
                kwargs={"external_id": self.library_filter.external_id},
            )
        )

        rules = body["data"]["relationships"]["rules"]
        self.assertEqual(
            {r["id"] for r in rules["data"]},
            set(
                LibraryFilterRule.objects.filter(
                    library_filter=self.library_filter
                ).values_list("external_id", flat=True)
            ),
        )
        self.assertNotIn("meta", rules)

    def test_no_route_sends_relationship_meta(self):
        names = api_route_names()
        checked = 0
        for name in names:
            if not name.endswith("-list"):
                continue
            with self.subTest(route=name):
                listed = self.get(self.list_url(name))
                documents = [listed]
                detail = name.replace("-list", "-detail")
                if (
                    detail in names
                    and detail not in DETAILS_WITHOUT_READ
                    and listed.get("data")
                ):
                    first = listed["data"][0]["id"]
                    documents.append(
                        self.get(reverse(detail, kwargs={"external_id": first}))
                    )
                for document in documents:
                    for field, relationship in self.relationships(document):
                        checked += 1
                        self.assertNotIn("meta", relationship, f"{name}: {field}")
        # Guards against a walk that silently reads nothing.
        self.assertGreater(checked, 0)


class TestRendererWithoutRelationships(TestCase):
    def test_none_from_the_package_is_passed_through(self):
        from unittest import mock

        from rest_framework_json_api.renderers import JSONRenderer

        from smplfrm.jsonapi.renderers import JsonApiRenderer

        with mock.patch.object(
            JSONRenderer, "extract_relationships", return_value=None
        ):
            self.assertIsNone(JsonApiRenderer.extract_relationships({}, {}, None))
