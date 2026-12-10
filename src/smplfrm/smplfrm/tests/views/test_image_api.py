import os
import tempfile

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from smplfrm.models import Image
from smplfrm.services import ImageService, LibraryService
from smplfrm.tests.library_filter_fixtures import (
    activate_filter,
    make_image,
    set_filtering,
)
from smplfrm.tests.tag_image_fixtures import write_tagged_image


class TestImageAPI(TestCase):
    """Test suite for Image API serialization with JSON:API format."""

    def setUp(self):
        self.client = APIClient()
        self.image = Image.objects.create(
            name="test", file_path="/tmp/", file_name="test.jpg"
        )

    def test_get_image_includes_view_count(self):
        """Test that image API response includes view_count in attributes."""
        response = self.client.get(f"/api/v1/images/{self.image.external_id}")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIn("view_count", body["data"]["attributes"])
        self.assertEqual(body["data"]["attributes"]["view_count"], 0)

    def test_get_image_does_not_expose_file_path(self):
        """Test that image API response does not contain file_path."""
        response = self.client.get(f"/api/v1/images/{self.image.external_id}")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertNotIn("file_path", body["data"]["attributes"])

    def test_list_images_does_not_expose_file_path(self):
        """Test that image list API response does not contain file_path."""
        response = self.client.get("/api/v1/images")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        for image in body["data"]:
            self.assertNotIn("file_path", image["attributes"])

    def test_get_image_returns_expected_fields_only(self):
        """Test that image API response contains exactly the expected fields."""
        response = self.client.get(f"/api/v1/images/{self.image.external_id}")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        expected_fields = {
            "name",
            "file_name",
            "created",
            "updated",
            "view_count",
        }
        self.assertEqual(set(body["data"]["attributes"].keys()), expected_fields)

    def test_get_image_json_api_structure(self):
        """Test that response follows JSON:API structure."""
        response = self.client.get(f"/api/v1/images/{self.image.external_id}")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIn("data", body)
        self.assertEqual(body["data"]["type"], "images")
        self.assertEqual(body["data"]["id"], self.image.external_id)
        self.assertIn("attributes", body["data"])


class TestImageListMeta(TestCase):
    """The image list ``meta`` holds pagination only.

    ``meta`` is for pagination, so no library-wide count rides along, not
    even when the active filter hides every image.
    """

    def setUp(self):
        self.client = APIClient()

    def list_body(self):
        response = self.client.get("/api/v1/images")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_empty_library_meta_is_pagination_only(self):
        body = self.list_body()

        self.assertEqual(set(body), {"data", "links", "meta"})
        self.assertEqual(
            body["meta"], {"pagination": {"page": 1, "pages": 1, "count": 0}}
        )

    def test_listed_images_meta_is_pagination_only(self):
        make_image("a.jpg")
        make_image("b.jpg")
        make_image("gone.jpg", deleted=True)

        body = self.list_body()

        self.assertEqual(
            body["meta"], {"pagination": {"page": 1, "pages": 1, "count": 2}}
        )

    def test_filter_hiding_every_image_adds_no_meta(self):
        make_image("a.jpg", tags=["beach"])
        make_image("b.jpg")
        set_filtering(True)
        activate_filter("frame")

        body = self.list_body()

        self.assertEqual(body["data"], [])
        self.assertEqual(
            body["meta"], {"pagination": {"page": 1, "pages": 1, "count": 0}}
        )


class TestImageListAfterScan(TestCase):
    """Photos found by a scan are listed by the image list endpoint."""

    def setUp(self):
        self.client = APIClient()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_upper_case_and_jpeg_extensions_are_listed(self):
        for name in ("a.jpg", "b.JPG", "c.jpeg"):
            write_tagged_image(os.path.join(self._tmp.name, name))
        with override_settings(
            SMPL_FRM_LIBRARY_DIRS=[self._tmp.name],
            SMPL_FRM_IMAGE_FORMATS=["jpg", "jpeg", "png"],
        ):
            LibraryService().scan()

        response = self.client.get("/api/v1/images")

        self.assertEqual(response.status_code, 200)
        listed = {image["attributes"]["file_name"] for image in response.json()["data"]}
        self.assertEqual(listed, {"a.jpg", "b.JPG", "c.jpeg"})


class TestImageDimensionBoundsExploration(TestCase):
    """Test suite for invalid dimension parameter handling."""

    def setUp(self):
        self.client = APIClient()
        self.image = Image.objects.create(
            name="test", file_path="/tmp/", file_name="test.jpg"
        )

    def test_display_image_non_numeric_width_returns_400(self):
        """Test that non-numeric width returns 400."""
        response = self.client.get(
            f"/api/v1/images/{self.image.external_id}/display?filter[width]=abc&filter[height]=100"
        )
        self.assertEqual(response.status_code, 400)

    def test_display_image_zero_width_returns_400(self):
        """Test that zero width returns 400."""
        response = self.client.get(
            f"/api/v1/images/{self.image.external_id}/display?filter[width]=0&filter[height]=100"
        )
        self.assertEqual(response.status_code, 400)

    def test_display_image_negative_width_returns_400(self):
        """Test that negative width returns 400."""
        response = self.client.get(
            f"/api/v1/images/{self.image.external_id}/display?filter[width]=-50&filter[height]=100"
        )
        self.assertEqual(response.status_code, 400)

    def test_display_image_exceeds_max_dimension_returns_400(self):
        """Test that dimensions exceeding MAX_IMAGE_DIMENSION return 400."""
        response = self.client.get(
            f"/api/v1/images/{self.image.external_id}/display?filter[width]=99999&filter[height]=99999"
        )
        self.assertEqual(response.status_code, 400)


class TestImageDimensionBoundsPreservation(TestCase):
    """Test suite for valid dimension parameter handling."""

    def setUp(self):
        self.client = APIClient()
        self.image_service = ImageService()
        LibraryService().scan()
        self.image = self.image_service.list()[0]
        self.uri = "/api/v1/images"

    def test_display_image_with_valid_dimensions_returns_200(self):
        """Test that valid dimensions return 200 with image data."""
        response = self.client.get(
            f"{self.uri}/{self.image.external_id}/display?filter[width]=800&filter[height]=600"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-type"], "image/jpeg")
        self.assertGreater(len(response.content), 0)

    def test_display_image_default_dimensions_returns_200(self):
        """Test that omitted dimensions default to 100x100 and return 200."""
        response = self.client.get(f"{self.uri}/{self.image.external_id}/display")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-type"], "image/jpeg")
        self.assertGreater(len(response.content), 0)

    def test_display_image_file_not_found_returns_403(self):
        """Test that a missing file on disk returns an empty-body 403 (anti-enumeration)."""
        missing_image = Image.objects.create(
            name="missing", file_path="/does/not/exist/", file_name="gone.jpg"
        )
        response = self.client.get(
            f"{self.uri}/{missing_image.external_id}/display?filter[width]=100&filter[height]=100"
        )
        # FileNotFoundError in image_manipulation is collapsed into the same
        # empty-body 403 as an unknown external_id, per anti-enumeration policy.
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.content, b"")

    def test_display_image_with_filter_syntax(self):
        """Test that filter[width]/filter[height] syntax works for consistency."""
        response = self.client.get(
            f"{self.uri}/{self.image.external_id}/display?filter[width]=800&filter[height]=600"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-type"], "image/jpeg")
        self.assertGreater(len(response.content), 0)
