"""Only one library scan runs at a time, whatever started it."""

import os
from unittest import mock

from django.test import TestCase
from django.test.utils import override_settings
from redis.exceptions import LockError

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

    def test_lost_lock_stops_the_scan_and_fails_its_task(self):
        original = LibraryService._save_image

        def expire_lock_then_save(service, *args):
            # The key is gone, as if the TTL ran out mid-scan, so the next
            # renewal finds the lock no longer owned.
            self.other_scan.redis.delete(SCAN_LOCK_KEY)
            return original(service, *args)

        with mock.patch.object(LibraryService, "_save_image", expire_lock_then_save):
            with self.assertLogs("smplfrm.services.library_service", "WARNING") as logs:
                with self.assertRaises(LockError):
                    LibraryService().scan()
        self.assertEqual(_rescan_tasks().get().status, Status.FAILED)
        self.assertIn("lock expired before the scan ended", "\n".join(logs.output))

    def test_lock_expired_at_release_is_logged_not_raised(self):
        lock = mock.Mock()
        lock.acquire.return_value = True
        lock.release.side_effect = LockError("not owned")
        with (
            mock.patch("smplfrm.services.library_service.scan_lock", return_value=lock),
            mock.patch.object(LibraryService, "_scan", return_value=0),
        ):
            with self.assertLogs("smplfrm.services.library_service", "WARNING") as logs:
                self.assertEqual(LibraryService().scan(), 0)
        self.assertIn("lock expired before the scan ended", "\n".join(logs.output))

    def test_skipped_scan_with_an_unknown_task_id_does_nothing(self):
        self.assertTrue(self.other_scan.acquire(blocking=False))
        self.assertEqual(LibraryService().scan(task_id="no-such-task"), 0)
        self.assertFalse(_rescan_tasks().exists())

    def test_marking_photos_missing_renews_the_lock(self):
        for n in range(5):
            ImageService().create(
                {
                    "name": f"gone{n}",
                    "file_path": f"/gone/{n}.jpg",
                    "file_name": f"{n}.jpg",
                }
            )
        lock = mock.Mock()
        with mock.patch("smplfrm.services.library_service.MISSING_RENEW_EVERY", 2):
            LibraryService()._mark_missing_images_as_deleted([], lock)
        self.assertEqual(lock.reacquire.call_count, 2)
        self.assertFalse(ImageService().list(deleted=False).exists())

    def test_scan_lock_reuses_one_redis_client(self):
        self.assertIs(scan_lock().redis, scan_lock().redis)
