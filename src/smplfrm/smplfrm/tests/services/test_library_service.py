import os
import tempfile
from unittest import mock

from django.test import TestCase
from django.test.utils import override_settings
from smplfrm.models import ImageTag, Tag
from smplfrm.models.task import Task, TaskType
from smplfrm.services import ImageService, LibraryService, TaskService
from smplfrm.services.library.tag_extractor import TagExtractor
from smplfrm.tests.library_filter_fixtures import activate_filter, set_filtering
from smplfrm.tests.tag_image_fixtures import write_tagged_image, xmp_packet

test_library = [
    os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "library"))
]


@override_settings(SMPL_FRM_LIBRARY_DIRS=test_library)
class TestLibraryService(TestCase):
    def setUp(self):

        self.library_service = LibraryService()
        self.image_service = ImageService()
        self.task_service = TaskService()

    def test_scan(self):
        # verify that as task was created when one is not provided
        old_task_count = self.task_service.list(
            task_type=TaskType.RESCAN_LIBRARY
        ).count()
        self.library_service.scan()

        images = self.image_service.list(deleted=False)

        self.assertIsNotNone(images, "Images should not be None")
        self.assertEqual(len(images), 3, f"Expected 3 images but found {len(images)}")

        # mark images as deleted that do exist on the file system and
        # verify scan marks them as non deleted
        valid_image = images[0]
        valid_image.deleted = True
        valid_image.save()

        # add images that are not present on the filesystem and verify
        # scan marks them as deleteXd
        image_data = {
            "name": "should_be_deleted",
            "file_path": "./filePathDoesNotExist/",
            "file_name": "fileNameDoesNotExist.jpg",
        }
        created_image = self.image_service.create(image_data)
        self.assertFalse(created_image.deleted, "Image should not be deleted")

        self.library_service.scan()
        self.image_service.read(ext_id=created_image.external_id, deleted=True)
        undeleted_image = self.image_service.read(ext_id=valid_image.external_id)

        # verify metadata exif
        image_meta = undeleted_image.meta
        self.assertIsNotNone(image_meta)
        self.assertIsNotNone(image_meta.exif)

        # verify a new tasks was created, 1 each time scan() is called
        new_task_count = self.task_service.list(
            task_type=TaskType.RESCAN_LIBRARY
        ).count()
        self.assertEqual(
            old_task_count + 2, new_task_count, "A new task should have been created"
        )

    def test_cast_to_json_compatible_converts_tuples_to_lists(self):
        """Normalize tuple-shaped EXIF values as JSON arrays.

        Tuples are serializable by Python's JSON encoder, but explicit conversion
        ensures nested EXIF values pass through the same normalization path.
        """
        from PIL.TiffImagePlugin import IFDRational

        # Test tuple conversion
        result = self.library_service._cast_to_json_compatible((1, 2, 3))
        self.assertIsInstance(result, list, "Tuples should be converted to lists")
        self.assertEqual(result, [1, 2, 3])

        # Test nested tuple conversion
        result = self.library_service._cast_to_json_compatible(((1, 2), (3, 4)))
        self.assertEqual(result, [[1, 2], [3, 4]])

        # Test tuple with IFDRational (common in EXIF data)
        rational = IFDRational(3, 2)
        result = self.library_service._cast_to_json_compatible((rational, 100))
        self.assertIsInstance(result, list)
        self.assertIsInstance(result[0], float)
        self.assertEqual(result, [1.5, 100])

        # Test dict with tuple values
        result = self.library_service._cast_to_json_compatible(
            {"key": (1, 2), "nested": {"inner": (3, 4)}}
        )
        self.assertEqual(result, {"key": [1, 2], "nested": {"inner": [3, 4]}})

        # Test bytes (another EXIF type)
        result = self.library_service._cast_to_json_compatible(b"test")
        self.assertEqual(result, "test")

    def test_cast_to_json_compatible_replaces_non_finite_numbers(self):
        """Replace non-finite EXIF numbers that SQLite rejects as invalid JSON."""
        from PIL.TiffImagePlugin import IFDRational

        result = self.library_service._cast_to_json_compatible(
            {
                "zero_denominator": IFDRational(0, 0),
                "nested": (float("nan"), float("inf"), float("-inf")),
            }
        )

        self.assertEqual(
            result,
            {
                "zero_denominator": None,
                "nested": [None, None, None],
            },
        )

    def test_non_finite_exif_is_persisted_as_json_null(self):
        """Persist undefined EXIF rationals as JSON null instead of invalid NaN."""
        from PIL.TiffImagePlugin import IFDRational
        from smplfrm.models import ImageMetadata

        image = self.image_service.create(
            {
                "name": "non-finite-exif.jpg",
                "file_path": "/library/non-finite-exif.jpg",
                "file_name": "non-finite-exif.jpg",
            }
        )
        exif = {
            "DigitalZoomRatio": self.library_service._cast_to_json_compatible(
                IFDRational(0, 0)
            )
        }

        image_meta = ImageMetadata.objects.create(image=image, exif=exif)

        image_meta.refresh_from_db()
        self.assertIsNone(image_meta.exif["DigitalZoomRatio"])

    def test_save_image_meta_propagates_update_errors(self):
        """Do not treat an existing metadata write failure as a missing record."""
        from types import SimpleNamespace
        from unittest.mock import patch

        from django.db import IntegrityError

        image = SimpleNamespace(
            file_path="/library/existing.jpg",
            meta=SimpleNamespace(exif={}),
        )
        error = IntegrityError("invalid EXIF JSON")

        with (
            patch.object(
                self.library_service,
                "_extract_metadata",
                return_value={"DateTime": "2024:01:01 00:00:00"},
            ),
            patch.object(
                self.library_service.image_metadata_service,
                "update",
                side_effect=error,
            ),
            patch.object(
                self.library_service.image_metadata_service,
                "create",
            ) as mock_create,
        ):
            with self.assertRaises(IntegrityError):
                self.library_service.save_image_meta(image)

        mock_create.assert_not_called()


@override_settings(SMPL_FRM_LIBRARY_DIRS=test_library)
class TestLibraryScanProgress(TestCase):
    """Test suite for LibraryService.scan progress reporting."""

    def test_scan_calls_reporting_methods(self):
        """Test that scan calls initiate_task, report_task, and complete_task."""
        from unittest.mock import patch, call

        service = LibraryService()

        with (
            patch.object(service, "initiate_task") as mock_init,
            patch.object(service, "report_task") as mock_report,
            patch.object(service, "complete_task") as mock_complete,
        ):
            service.scan(task_id="test-id")

            # initiate_task called once with task_id and total file count
            mock_init.assert_called_once_with("test-id", 3)

            # report_task called once per image (3 in test library)
            self.assertEqual(mock_report.call_count, 3)
            mock_report.assert_has_calls([call(1), call(2), call(3)])

            # complete_task called once at the end
            mock_complete.assert_called_once()

    def test_scan_starts_task_after_initiation(self):
        """Test that initiate_task sets task status to running."""
        task = Task.objects.create(task_type=TaskType.RESCAN_LIBRARY)
        service = LibraryService()

        from unittest.mock import patch

        statuses = []

        with patch.object(
            service,
            "report_task",
            side_effect=lambda p: statuses.append(
                Task.objects.get(external_id=task.external_id).status
            ),
        ):
            service.scan(task_id=task.external_id)

        # Task was running during report_task calls
        self.assertTrue(all(s == "running" for s in statuses))

    def test_scan_marks_task_as_failed_on_error(self):
        """Test that scan calls fail_task with error message when an exception occurs."""
        from unittest.mock import patch

        task = Task.objects.create(task_type=TaskType.RESCAN_LIBRARY)
        service = LibraryService()

        with patch.object(
            service.image_service,
            # Was "create". A per-photo failure is now skipped, so the
            # scan-level lookup is what fails the whole task.
            "read_by_file_name_and_file_path",
            side_effect=RuntimeError("db write failed"),
        ):
            with self.assertRaises(RuntimeError):
                service.scan(task_id=task.external_id)

        task.refresh_from_db()
        self.assertEqual(task.status, "failed")
        self.assertEqual(task.error, "Library scan operation failed")

    def test_scan_logs_original_exception_on_error(self):
        """Test that scan logs the original exception with exc_info=True."""
        from unittest.mock import patch

        task = Task.objects.create(task_type=TaskType.RESCAN_LIBRARY)
        service = LibraryService()

        with (
            patch.object(
                service.image_service,
                # Was "create". A per-photo failure is now skipped, so
                # the scan-level lookup is what fails the whole task.
                "read_by_file_name_and_file_path",
                side_effect=RuntimeError("db write failed"),
            ),
            patch("smplfrm.services.task_reporting_service.logger") as mock_logger,
        ):
            with self.assertRaises(RuntimeError):
                service.scan(task_id=task.external_id)

            # Verify logger.error was called with the original exception and exc_info=True
            mock_logger.error.assert_called_once()
            call_args = mock_logger.error.call_args
            self.assertIn("Task execution error", call_args[0][0])
            self.assertIsInstance(call_args[0][1], RuntimeError)
            self.assertEqual(str(call_args[0][1]), "db write failed")
            self.assertTrue(call_args[1].get("exc_info"))

    def test_scan_does_not_store_internal_error_details(self):
        """Test that scan does NOT store internal error details in task failure record."""
        from unittest.mock import patch

        task = Task.objects.create(task_type=TaskType.RESCAN_LIBRARY)
        service = LibraryService()

        # Use a realistic internal error message with sensitive details
        internal_error = RuntimeError(
            "UNIQUE constraint failed: smplfrm_image.file_path at line 42 in database.py"
        )

        with patch.object(
            service.image_service,
            # Was "create". A per-photo failure is now skipped, so the
            # scan-level lookup is what fails the whole task.
            "read_by_file_name_and_file_path",
            side_effect=internal_error,
        ):
            with self.assertRaises(RuntimeError):
                service.scan(task_id=task.external_id)

        task.refresh_from_db()
        # Verify the task error contains only the sanitized message
        self.assertEqual(task.error, "Library scan operation failed")
        # Verify internal details are NOT in the task error
        self.assertNotIn("UNIQUE constraint", task.error)
        self.assertNotIn("smplfrm_image", task.error)
        self.assertNotIn("database.py", task.error)
        self.assertNotIn("line 42", task.error)


class TestLibraryScanTags(TestCase):
    """The scan stores the keywords embedded in each image."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.library_dir = self._tmp.name

    def write(self, name, **metadata):
        return write_tagged_image(os.path.join(self.library_dir, name), **metadata)

    def scan(self):
        with override_settings(SMPL_FRM_LIBRARY_DIRS=[self.library_dir]):
            LibraryService().scan()

    def linked_values(self, file_name):
        return set(
            ImageTag.objects.filter(image__file_name=file_name).values_list(
                "tag__value", flat=True
            )
        )

    def test_scan_stores_embedded_tags(self):
        self.write(
            "tagged.jpg",
            xp_keywords=["Frame"],
            xmp=xmp_packet(subjects=["Beach"]),
        )

        self.scan()

        self.assertEqual(self.linked_values("tagged.jpg"), {"frame", "beach"})

    def test_rescan_drops_removed_tags(self):
        self.write("tagged.jpg", xp_keywords=["Frame", "Beach"])
        self.scan()

        self.write("tagged.jpg", xp_keywords=["Beach"])
        self.scan()

        self.assertEqual(self.linked_values("tagged.jpg"), {"beach"})
        self.assertTrue(Tag.objects.filter(value="frame").exists())

    def test_scan_is_idempotent_for_tags(self):
        self.write("tagged.jpg", xp_keywords=["Frame"])
        self.scan()
        self.scan()

        self.assertEqual(Tag.objects.count(), 1)
        self.assertEqual(ImageTag.objects.count(), 1)

    def test_broken_tag_source_does_not_stop_ingest(self):
        self.write("tagged.jpg", xp_keywords=["Frame"], iptc_keywords=[b"Beach"])

        with mock.patch.object(
            TagExtractor, "_read_exif", side_effect=ValueError("bad exif")
        ):
            self.scan()

        self.assertTrue(
            self.image_exists("tagged.jpg"), "Image should still be ingested"
        )
        self.assertEqual(self.linked_values("tagged.jpg"), {"beach"})

    def test_untagged_image_is_ingested_without_tags(self):
        self.write("plain.jpg")

        self.scan()

        self.assertTrue(self.image_exists("plain.jpg"))
        self.assertEqual(self.linked_values("plain.jpg"), set())

    def image_exists(self, file_name):
        return ImageService().list(file_name=file_name, deleted=False).exists()


class TestLibraryScanIgnoresFiltering(TestCase):
    """Filtering hides images when serving them; the scan still ingests all."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        write_tagged_image(
            os.path.join(self._tmp.name, "framed.jpg"), xp_keywords=["Frame"]
        )
        write_tagged_image(
            os.path.join(self._tmp.name, "beach.jpg"), xp_keywords=["Beach"]
        )
        write_tagged_image(os.path.join(self._tmp.name, "plain.jpg"))

    def scan_counts(self):
        with override_settings(SMPL_FRM_LIBRARY_DIRS=[self._tmp.name]):
            LibraryService().scan()
        return (
            ImageService().list(deleted=False).count(),
            Tag.objects.count(),
            ImageTag.objects.count(),
        )

    def test_scan_results_do_not_depend_on_filter_state(self):
        off = self.scan_counts()

        set_filtering(True)
        on_without_filter = self.scan_counts()

        activate_filter("frame")
        on_with_filter = self.scan_counts()

        self.assertEqual(off, (3, 2, 2))
        self.assertEqual(on_without_filter, off)
        self.assertEqual(on_with_filter, off)


class TestLibraryScanFormats(TestCase):
    """The scan matches file extensions case-insensitively."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def write(self, name, image_format="JPEG"):
        write_tagged_image(os.path.join(self._tmp.name, name), image_format)

    def scanned_names(self, formats):
        with override_settings(
            SMPL_FRM_LIBRARY_DIRS=[self._tmp.name], SMPL_FRM_IMAGE_FORMATS=formats
        ):
            LibraryService().scan()
        return set(
            ImageService().list(deleted=False).values_list("file_name", flat=True)
        )

    def test_default_formats_find_upper_case_and_jpeg_extensions(self):
        self.write("a.jpg")
        self.write("b.JPG")
        self.write("c.jpeg")

        self.assertEqual(
            self.scanned_names(["jpg", "jpeg", "png"]), {"a.jpg", "b.JPG", "c.jpeg"}
        )

    def test_mixed_case_formats_from_the_environment_match(self):
        from smplfrm.settings import _parse_image_formats

        self.write("x.jpg")
        self.write("y.PNG", image_format="PNG")
        self.write("z.gif", image_format="GIF")

        self.assertEqual(
            self.scanned_names(_parse_image_formats(" JPG, Png ")), {"x.jpg", "y.PNG"}
        )


class TestLibraryScanSkipsBadPhotos(TestCase):
    """One photo that fails is logged and skipped; the scan goes on."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.library_dir = self._tmp.name
        for name in ("a.jpg", "b.jpg", "c.jpg"):
            write_tagged_image(os.path.join(self.library_dir, name))

    def scan(self, service=None):
        service = service or LibraryService()
        with override_settings(SMPL_FRM_LIBRARY_DIRS=[self.library_dir]):
            return service.scan()

    def test_photo_without_exif_date_is_ingested_with_no_date(self):
        """A photo with no EXIF and no YYYY/MM folder no longer stops the scan."""
        from smplfrm.services.config_service import ConfigService

        config = ConfigService().load_config()
        config.force_date_from_path = False
        config.save()

        skipped = self.scan()

        self.assertEqual(0, skipped)
        images = ImageService().list(deleted=False)
        self.assertEqual(3, images.count())
        for image in images:
            self.assertIsNone(image.meta.taken)

    def test_scan_continues_past_a_failing_photo(self):
        service = LibraryService()
        real_save = service.save_image_meta

        def fail_on_b(image):
            if image.file_name == "b.jpg":
                raise ValueError("broken photo")
            real_save(image)

        with (
            mock.patch.object(service, "save_image_meta", side_effect=fail_on_b),
            self.assertLogs("smplfrm.services.library_service", level="INFO") as logs,
        ):
            skipped = self.scan(service)

        self.assertEqual(1, skipped)
        names = set(
            ImageService().list(deleted=False).values_list("file_name", flat=True)
        )
        self.assertEqual({"a.jpg", "c.jpg"}, names)

        errors = [r for r in logs.records if r.levelname == "ERROR"]
        self.assertEqual(1, len(errors))
        self.assertIn("b.jpg", errors[0].getMessage())
        # The error text comes once, from the traceback, not the message.
        self.assertNotIn("broken photo", errors[0].getMessage())
        self.assertEqual("broken photo", str(errors[0].exc_info[1]))
        self.assertTrue(
            any("1 of 3 photo(s) skipped" in r.getMessage() for r in logs.records)
        )

        task = Task.objects.filter(task_type=TaskType.RESCAN_LIBRARY).latest("created")
        self.assertEqual("completed", task.status)

    def test_known_photo_that_fails_is_not_marked_deleted(self):
        self.scan()
        service = LibraryService()

        with mock.patch.object(
            service, "save_image_meta", side_effect=ValueError("broken photo")
        ):
            with self.assertLogs("smplfrm.services.library_service", level="ERROR"):
                skipped = self.scan(service)

        self.assertEqual(3, skipped)
        self.assertEqual(3, ImageService().list(deleted=False).count())

    def test_soft_deleted_photo_that_fails_stays_hidden(self):
        """A failed photo keeps the state it had before the scan."""
        self.scan()
        hidden = ImageService().list(file_name="b.jpg")[0]
        hidden.deleted = True
        hidden.save()

        service = LibraryService()
        real_save = service.save_image_meta

        def fail_on_b(image):
            if image.file_name == "b.jpg":
                raise ValueError("broken photo")
            real_save(image)

        with mock.patch.object(service, "save_image_meta", side_effect=fail_on_b):
            with self.assertLogs("smplfrm.services.library_service", level="ERROR"):
                self.assertEqual(1, self.scan(service))

        hidden.refresh_from_db()
        self.assertTrue(hidden.deleted)
        names = set(
            ImageService().list(deleted=False).values_list("file_name", flat=True)
        )
        self.assertEqual({"a.jpg", "c.jpg"}, names)

    def test_all_photos_skipped_fails_the_task(self):
        service = LibraryService()
        with (
            mock.patch.object(
                service, "save_image_meta", side_effect=ValueError("broken photo")
            ),
            self.assertLogs("smplfrm.services.library_service", level="INFO") as logs,
        ):
            skipped = self.scan(service)

        self.assertEqual(3, skipped)
        warnings = [r.getMessage() for r in logs.records if r.levelname == "WARNING"]
        self.assertTrue(any("3 of 3 photo(s) skipped" in m for m in warnings))

        task = Task.objects.filter(task_type=TaskType.RESCAN_LIBRARY).latest("created")
        self.assertEqual("failed", task.status)
        self.assertEqual("All 3 photos were skipped. See the server log.", task.error)
        self.assertNotIn(self.library_dir, task.error)

    def test_empty_library_completes(self):
        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        with override_settings(SMPL_FRM_LIBRARY_DIRS=[empty.name]):
            self.assertEqual(0, LibraryService().scan())

        task = Task.objects.filter(task_type=TaskType.RESCAN_LIBRARY).latest("created")
        self.assertEqual("completed", task.status)

    def test_empty_folder_with_shown_photos_hides_nothing_and_fails(self):
        # An unmounted or unreadable library looks like an empty folder.
        self.scan(LibraryService())
        shown = set(ImageService().list(deleted=False).values_list("id", flat=True))
        self.assertTrue(shown)

        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        with (
            override_settings(SMPL_FRM_LIBRARY_DIRS=[empty.name]),
            self.assertLogs("smplfrm.services.library_service", "WARNING") as logs,
        ):
            self.assertEqual(0, LibraryService().scan())

        still_shown = ImageService().list(deleted=False).values_list("id", flat=True)
        self.assertEqual(shown, set(still_shown))
        task = Task.objects.filter(task_type=TaskType.RESCAN_LIBRARY).latest("created")
        self.assertEqual("failed", task.status)
        self.assertEqual("No photos found; the library may not be mounted.", task.error)
        self.assertNotIn(empty.name, task.error)
        self.assertIn("1 library folder(s)", "\n".join(logs.output))

    def test_scan_library_task_returns_skip_count(self):
        from smplfrm.tasks.tasks import scan_library

        with mock.patch.object(
            LibraryService, "save_image_meta", side_effect=ValueError("broken photo")
        ):
            with (
                override_settings(SMPL_FRM_LIBRARY_DIRS=[self.library_dir]),
                self.assertLogs("smplfrm.services.library_service", level="ERROR"),
            ):
                self.assertEqual(3, scan_library())

    def test_rescan_updates_the_date_of_a_known_photo(self):
        from smplfrm.services.config_service import ConfigService

        config = ConfigService().load_config()
        config.force_date_from_path = False
        config.save()

        self.scan()
        image = ImageService().list(file_name="a.jpg")[0]
        self.assertIsNone(image.meta.taken)

        service = LibraryService()
        real_extract = service._extract_metadata

        def dated(path):
            tags = real_extract(path)
            tags["DateTimeOriginal"] = "2001:01:01 01:01:01"
            return tags

        with mock.patch.object(service, "_extract_metadata", side_effect=dated):
            self.scan(service)

        image.meta.refresh_from_db()
        self.assertEqual(2001, image.meta.taken.year)

    def test_database_errors_still_fail_the_scan(self):
        from django.db import OperationalError

        service = LibraryService()
        with mock.patch.object(
            service.image_service,
            "create",
            side_effect=OperationalError("database is locked"),
        ):
            with self.assertRaises(OperationalError):
                self.scan(service)

        task = Task.objects.filter(task_type=TaskType.RESCAN_LIBRARY).latest("created")
        self.assertEqual("failed", task.status)

    def test_lost_connection_still_fails_the_scan(self):
        from django.db import InterfaceError

        service = LibraryService()
        with mock.patch.object(
            service.image_service,
            "create",
            side_effect=InterfaceError("connection already closed"),
        ):
            with self.assertRaises(InterfaceError):
                self.scan(service)

        task = Task.objects.filter(task_type=TaskType.RESCAN_LIBRARY).latest("created")
        self.assertEqual("failed", task.status)


class TestExtractMetadataDates(TestCase):
    """Date tags stored in the EXIF sub-IFD are kept in the exif dict."""

    def test_exif_sub_ifd_dates_are_extracted(self):
        from PIL import Image as PIL_Image
        from PIL.ExifTags import IFD, Base

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "dated.jpg")
            exif = PIL_Image.Exif()
            exif[Base.DateTime] = "2003:03:03 03:03:03"
            exif_ifd = exif.get_ifd(IFD.Exif)
            exif_ifd[Base.DateTimeOriginal] = "2001:01:01 01:01:01"
            exif_ifd[Base.DateTimeDigitized] = "2002:02:02 02:02:02"
            PIL_Image.new("RGB", (4, 4)).save(path, "JPEG", exif=exif)

            tags = LibraryService()._extract_metadata(path)

        self.assertEqual("2001:01:01 01:01:01", tags["DateTimeOriginal"])
        self.assertEqual("2002:02:02 02:02:02", tags["DateTimeDigitized"])
        self.assertEqual("2003:03:03 03:03:03", tags["DateTime"])

    def test_unreadable_exif_sub_ifd_keeps_other_tags(self):
        from PIL import Image as PIL_Image
        from PIL.ExifTags import Base

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "dated.jpg")
            exif = PIL_Image.Exif()
            exif[Base.DateTime] = "2003:03:03 03:03:03"
            PIL_Image.new("RGB", (4, 4)).save(path, "JPEG", exif=exif)

            with (
                mock.patch.object(
                    PIL_Image.Exif, "get_ifd", side_effect=ValueError("bad IFD")
                ),
                self.assertLogs(
                    "smplfrm.services.library_service", level="WARNING"
                ) as logs,
            ):
                tags = LibraryService()._extract_metadata(path)

        self.assertEqual("2003:03:03 03:03:03", tags["DateTime"])
        self.assertNotIn("DateTimeOriginal", tags)
        self.assertIn("Failed to read EXIF dates", logs.output[0])
