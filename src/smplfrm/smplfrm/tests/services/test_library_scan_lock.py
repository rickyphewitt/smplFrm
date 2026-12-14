"""Only one library scan runs at a time, whatever started it."""

import os
from unittest import mock

from django.test import TestCase
from django.test.utils import override_settings

from smplfrm.models.task import Status, Task, TaskType
from smplfrm.services import CacheService, ImageService, LibraryService, TaskService
from smplfrm.services.library_service import (
    SCAN_LOCK_KEY,
    SCAN_LOCK_TIMEOUT,
    scan_lock,
)

test_library = [
    os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "library"))
]


def _rescan_tasks():
    return Task.objects.filter(task_type=TaskType.RESCAN_LIBRARY, deleted=False)


@override_settings(SMPL_FRM_LIBRARY_DIRS=test_library)
class TestLibraryScanLock(TestCase):
    def setUp(self):
        self.task_service = TaskService()
        self.other_scan = scan_lock()

    def tearDown(self):
        if self.other_scan.owned():
            self.other_scan.release()

    def test_scheduled_scan_is_skipped_while_another_runs(self):
        self.assertTrue(self.other_scan.acquire(blocking=False))
        with self.assertLogs("smplfrm.services.library_service", "INFO") as logs:
            self.assertEqual(LibraryService().scan(), 0)
        self.assertIn("another scan is already running", "\n".join(logs.output))
        self.assertFalse(_rescan_tasks().exists())
        self.assertFalse(ImageService().list().exists())

    def test_manual_scan_is_skipped_and_its_task_marked_failed(self):
        self.assertTrue(self.other_scan.acquire(blocking=False))
        task = self.task_service.create({"task_type": TaskType.RESCAN_LIBRARY})
        LibraryService().scan(task_id=task.external_id)
        task.refresh_from_db()
        self.assertEqual(task.status, Status.FAILED)
        self.assertIn("another library scan", task.error)
        self.assertFalse(ImageService().list().exists())

    def test_lock_is_held_with_a_ttl_during_the_scan_and_released_after(self):
        held, ttls = [], []
        original = LibraryService._save_image

        def save_and_check(service, *args):
            held.append(not self.other_scan.acquire(blocking=False))
            # A TTL means a worker that dies here cannot keep the lock.
            ttls.append(self.other_scan.redis.ttl(SCAN_LOCK_KEY))
            return original(service, *args)

        with mock.patch.object(LibraryService, "_save_image", save_and_check):
            LibraryService().scan()
        self.assertTrue(held)
        self.assertTrue(all(held))
        self.assertTrue(all(0 < ttl <= SCAN_LOCK_TIMEOUT for ttl in ttls))
        self.assertTrue(self.other_scan.acquire(blocking=False))

    def test_lock_is_released_when_the_scan_fails(self):
        with mock.patch.object(
            LibraryService,
            "_mark_missing_images_as_deleted",
            side_effect=RuntimeError("boom"),
        ):
            with self.assertRaises(RuntimeError):
                LibraryService().scan()
        self.assertTrue(self.other_scan.acquire(blocking=False))

    def test_scheduled_scan_is_skipped_while_a_manual_rescan_is_queued(self):
        queued = self.task_service.create({"task_type": TaskType.RESCAN_LIBRARY})
        self.assertEqual(LibraryService().scan(), 0)
        queued.refresh_from_db()
        self.assertEqual(queued.status, Status.PENDING)
        self.assertEqual(_rescan_tasks().count(), 1)
        self.assertFalse(ImageService().list().exists())

    def test_clear_cache_does_not_remove_the_lock(self):
        self.assertTrue(self.other_scan.acquire(blocking=False))
        CacheService().clear()
        self.assertEqual(LibraryService().scan(), 0)
        self.assertFalse(ImageService().list().exists())

    def test_running_task_left_by_a_crash_is_failed_and_the_scan_runs(self):
        abandoned = self.task_service.create({"task_type": TaskType.RESCAN_LIBRARY})
        self.task_service.start(abandoned)
        LibraryService().scan()
        abandoned.refresh_from_db()
        self.assertEqual(abandoned.status, Status.FAILED)
        self.assertEqual(_rescan_tasks().filter(status=Status.COMPLETED).count(), 1)
        self.assertTrue(ImageService().list(deleted=False).exists())
