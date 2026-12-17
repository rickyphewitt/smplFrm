"""The config's library filter on /api/v1/configs.

A config links a filter with the ``library_filter`` relationship and turns
it on with the ``library_filter_enabled`` attribute. The filter applies only
when both are set; otherwise every photo shows. PUT and POST must send both
(complete PUT), and a read-only preset may change them without being copied.
"""

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from smplfrm.models import Config, LibraryFilter
from smplfrm.tests.library_filter_fixtures import activate_filter, make_image

URI = "/api/v1/configs"
JSONAPI = "application/vnd.api+json"


class TestConfigLibraryFilter(TestCase):
    def setUp(self):
        self.client = APIClient()
        Config.objects.all().delete()
        self.preset = Config.objects.create(name="smplFrm Default", is_active=True)
        self.custom = Config.objects.create(name="custom-1")
        self.library_filter = LibraryFilter.objects.create(name="frame")

    def attributes(self, config):
        response = self.client.get(f"{URI}/{config.external_id}")
        attributes = dict(response.json()["data"]["attributes"])
        attributes.pop("is_active")
        return attributes

    def body(self, config, relationship, **attributes):
        data = {"type": "configs", "attributes": attributes}
        if config is not None:
            data["id"] = config.external_id
        if relationship is not _MISSING:
            data["relationships"] = {"library_filter": {"data": relationship}}
        return {"data": data}

    def put(self, config, relationship, **changes):
        attributes = {**self.attributes(config), **changes}
        attributes = {k: v for k, v in attributes.items() if v is not _MISSING}
        return self.client.put(
            f"{URI}/{config.external_id}",
            self.body(config, relationship, **attributes),
            content_type=JSONAPI,
        )

    def link(self, library_filter=None):
        library_filter = library_filter or self.library_filter
        return {"type": "library_filters", "id": library_filter.external_id}

    def assert_error(self, response, code):
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json()["errors"][0]["code"], code)

    def test_get_shows_the_relationship(self):
        self.custom.library_filter = self.library_filter
        self.custom.save()

        data = self.client.get(f"{URI}/{self.custom.external_id}").json()["data"]

        self.assertEqual(
            data["relationships"]["library_filter"]["data"],
            {"type": "library_filters", "id": self.library_filter.external_id},
        )
        listed = {c["id"]: c for c in self.client.get(URI).json()["data"]}
        self.assertIsNone(
            listed[self.preset.external_id]["relationships"]["library_filter"]["data"]
        )

    def test_put_links_and_unlinks_a_filter(self):
        response = self.put(self.custom, self.link())

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.custom.refresh_from_db()
        self.assertEqual(self.custom.library_filter, self.library_filter)

        self.assertEqual(self.put(self.custom, None).status_code, status.HTTP_200_OK)
        self.custom.refresh_from_db()
        self.assertIsNone(self.custom.library_filter)

    def test_put_turns_the_switch_on_and_off_keeping_the_link(self):
        self.put(self.custom, self.link(), library_filter_enabled=True)
        self.custom.refresh_from_db()
        self.assertTrue(self.custom.library_filter_enabled)

        self.put(self.custom, self.link(), library_filter_enabled=False)
        self.custom.refresh_from_db()
        self.assertFalse(self.custom.library_filter_enabled)
        self.assertEqual(self.custom.library_filter, self.library_filter)

    def test_put_without_the_switch_is_rejected(self):
        response = self.put(self.custom, None, library_filter_enabled=_MISSING)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_put_on_a_preset_changes_the_filter_without_a_copy(self):
        count = Config.objects.count()

        response = self.put(self.preset, self.link())

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(Config.objects.count(), count)
        self.preset.refresh_from_db()
        self.assertEqual(self.preset.library_filter, self.library_filter)
        self.assertEqual(self.preset.name, "smplFrm Default")

        response = self.put(self.preset, self.link(), library_filter_enabled=True)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(Config.objects.count(), count)
        self.preset.refresh_from_db()
        self.assertTrue(self.preset.library_filter_enabled)

    def test_put_without_the_relationship_is_rejected(self):
        self.assert_error(self.put(self.custom, _MISSING), "library_filter_required")

    def test_put_naming_no_live_filter_is_rejected(self):
        gone = LibraryFilter.objects.create(name="gone", deleted=True)
        for relationship in (
            self.link(gone),
            {"type": "library_filters", "id": "unknownFilter001"},
            {"type": "tags", "id": self.library_filter.external_id},
        ):
            with self.subTest(relationship=relationship):
                self.assert_error(
                    self.put(self.custom, relationship), "library_filter_invalid"
                )
        self.custom.refresh_from_db()
        self.assertIsNone(self.custom.library_filter)

    def test_post_requires_and_stores_both(self):
        self.assert_error(
            self.client.post(
                URI,
                self.body(None, _MISSING, library_filter_enabled=True),
                content_type=JSONAPI,
            ),
            "library_filter_required",
        )
        self.assert_error(
            self.client.post(
                URI,
                self.body(None, self.link(), display_date=True),
                content_type=JSONAPI,
            ),
            "validation_error",
        )

        response = self.client.post(
            URI,
            self.body(None, self.link(), library_filter_enabled=True),
            content_type=JSONAPI,
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        created = Config.objects.get(external_id=response.json()["data"]["id"])
        self.assertEqual(created.library_filter, self.library_filter)
        self.assertTrue(created.library_filter_enabled)

    def test_the_active_configs_filter_decides_the_image_list(self):
        framed = make_image("framed.jpg", tags=["frame"])
        plain = make_image("plain.jpg")
        LibraryFilter.objects.all().delete()
        library_filter = activate_filter("frame")
        active = Config.objects.get(is_active=True)
        everything = {framed.external_id, plain.external_id}

        def listed():
            return {i["id"] for i in self.client.get("/api/v1/images").json()["data"]}

        # Linked but switched off: every photo.
        self.assertEqual(listed(), everything)
        self.put(active, self.link(library_filter), library_filter_enabled=True)
        self.assertEqual(listed(), {framed.external_id})
        # Switched on with no filter: every photo.
        self.put(active, None, library_filter_enabled=True)
        self.assertEqual(listed(), everything)


# Leaves the relationship or an attribute out of the request body.
_MISSING = object()
