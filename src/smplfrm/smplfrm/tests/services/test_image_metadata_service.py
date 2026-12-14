from django.test import TestCase
from smplfrm.services import ImageService
from smplfrm.services import LibraryService
from smplfrm.services import ImageMetadataService
import datetime


class TestImageService(TestCase):
    def setUp(self):
        self.image_metadata_service = ImageMetadataService()
        self.image_service = ImageService()
        # bootstrap the images
        LibraryService().scan()

    def test_metadata_and_date_is_populated_for_images(self):

        for image in self.image_service.list():
            image_meta = self.image_metadata_service.read_by_image_id(image.external_id)
            self.assertIsNotNone(image_meta)
            self.assertIsNotNone(image_meta.exif)

    def test_datetime_parsing(self):

        parsable_dates = [
            ("2014:10:18 13:49:12", datetime.datetime(2014, 10, 18, 13, 49, 12)),
            (
                "2014:07:25 19:39:59.283",
                datetime.datetime(2014, 7, 25, 19, 39, 59, 283000),
            ),
            (
                "2014:03:19 18:15:53+00:00",
                datetime.datetime(
                    2014, 3, 19, 18, 15, 53, tzinfo=datetime.timezone.utc
                ),
            ),
            # Was the raw string, which then failed to save into `taken`.
            # An unparsable value now means "no date", so the scan keeps going.
            ("UnparsableDate", None),
        ]

        for date, expected_date in parsable_dates:
            metadata = {"DateTime": date}
            parsed_datetime = self.image_metadata_service.parse_date_from_meta(metadata)
            self.assertEqual(expected_date, parsed_datetime)

    def test_datetime_folder_structure(self):
        import datetime

        image = self.image_service.list(
            file_name="bernd-dittrich-73scJ3UOdHM-unsplash.jpg"
        )[0]
        parsed_datetime = self.image_metadata_service.parse_date_from_path(
            image.file_path
        )
        self.assertEqual(datetime.datetime(2024, 11, 2, 0, 0, 1, 999), parsed_datetime)


class TestExtractDate(TestCase):
    """extract_date returns a datetime or None, never a string."""

    NO_DATE_PATH = "/library/holiday/photo.jpg"
    DATED_PATH = "/library/2019/06/photo.jpg"
    PATH_DATE = datetime.datetime(2019, 6, 2, 0, 0, 1, 999)

    def setUp(self):
        self.service = ImageMetadataService()

    def _extract(self, path, exif, from_path=False):
        from types import SimpleNamespace
        from unittest import mock

        from smplfrm.services.config_service import ConfigService

        config = SimpleNamespace(force_date_from_path=from_path)
        with mock.patch.object(ConfigService, "load_config", return_value=config):
            return self.service.extract_date(path, exif)

    def test_prefers_date_time_original(self):
        exif = {
            "DateTimeOriginal": "2001:01:01 01:01:01",
            "DateTimeDigitized": "2002:02:02 02:02:02",
            "DateTime": "2003:03:03 03:03:03",
        }
        self.assertEqual(
            datetime.datetime(2001, 1, 1, 1, 1, 1),
            self._extract(self.DATED_PATH, exif),
        )

    def test_falls_back_to_date_time_digitized(self):
        exif = {
            "DateTimeDigitized": "2002:02:02 02:02:02",
            "DateTime": "2003:03:03 03:03:03",
        }
        self.assertEqual(
            datetime.datetime(2002, 2, 2, 2, 2, 2),
            self._extract(self.DATED_PATH, exif),
        )

    def test_falls_back_to_date_time(self):
        exif = {"DateTime": "2003:03:03 03:03:03"}
        self.assertEqual(
            datetime.datetime(2003, 3, 3, 3, 3, 3),
            self._extract(self.DATED_PATH, exif),
        )

    def test_falls_back_to_path_when_exif_has_no_date(self):
        self.assertEqual(self.PATH_DATE, self._extract(self.DATED_PATH, {}))

    def test_returns_none_without_exif_date_or_dated_path(self):
        self.assertIsNone(self._extract(self.NO_DATE_PATH, {}))

    def test_skips_garbage_values_to_next_source(self):
        exif = {
            "DateTimeOriginal": "0000:00:00 00:00:00",
            "DateTimeDigitized": "    :  :     :  :  ",
            "DateTime": "2003:03:03 03:03:03",
        }
        self.assertEqual(
            datetime.datetime(2003, 3, 3, 3, 3, 3),
            self._extract(self.NO_DATE_PATH, exif),
        )

    def test_garbage_values_only_return_none(self):
        exif = {
            "DateTimeOriginal": "0000:00:00 00:00:00",
            "DateTimeDigitized": "",
            "DateTime": "Unknown",
        }
        self.assertIsNone(self._extract(self.NO_DATE_PATH, exif))

    def test_garbage_values_fall_back_to_path(self):
        exif = {"DateTimeOriginal": "0000:00:00 00:00:00", "DateTime": 12}
        self.assertEqual(self.PATH_DATE, self._extract(self.DATED_PATH, exif))

    def test_padding_and_trailing_nul_are_ignored(self):
        exif = {"DateTimeOriginal": "  2001:01:01 01:01:01\x00"}
        self.assertEqual(
            datetime.datetime(2001, 1, 1, 1, 1, 1),
            self._extract(self.NO_DATE_PATH, exif),
        )

    def test_date_only_value_is_not_a_date(self):
        """A value with no time matches no EXIF format and falls through."""
        exif = {"DateTimeOriginal": "2014:10:18"}
        self.assertEqual(self.PATH_DATE, self._extract(self.DATED_PATH, exif))
        self.assertIsNone(self._extract(self.NO_DATE_PATH, exif))

    def test_does_not_modify_exif(self):
        exif = {}
        self._extract(self.NO_DATE_PATH, exif)
        self.assertEqual({}, exif)

    def test_setting_on_uses_path_only(self):
        exif = {"DateTimeOriginal": "2001:01:01 01:01:01"}
        self.assertEqual(
            self.PATH_DATE, self._extract(self.DATED_PATH, exif, from_path=True)
        )
        self.assertIsNone(self._extract(self.NO_DATE_PATH, exif, from_path=True))

    def test_never_returns_a_string(self):
        cases = [
            {},
            {"DateTime": "Unknown"},
            {"DateTimeOriginal": "garbage"},
            {"DateTimeOriginal": None, "DateTime": ["2003:03:03 03:03:03"]},
            {"DateTime": "2003:03:03 03:03:03"},
        ]
        for exif in cases:
            for path in (self.NO_DATE_PATH, self.DATED_PATH):
                for from_path in (False, True):
                    with self.subTest(exif=exif, path=path, from_path=from_path):
                        result = self._extract(path, dict(exif), from_path)
                        self.assertTrue(
                            result is None or isinstance(result, datetime.datetime),
                            f"Expected datetime or None, got {result!r}",
                        )
