import logging
import os
from typing import Any, Dict, List, Optional

from PIL import Image as PIL_Image
from PIL import TiffImagePlugin
from PIL.ExifTags import IFD, TAGS, Base
import redis
from django.conf import settings
from django.db import IntegrityError, InterfaceError, OperationalError, transaction
from redis.exceptions import LockError
from redis.lock import Lock

from smplfrm.settings import BASE_DIR
from smplfrm.services.task_reporting_service import TaskReportingService
from smplfrm.models.task import Status, TaskType

logger = logging.getLogger(__name__)

# One scan at a time, across every worker process: a Redis lock, taken
# before a scan writes anything and released when it ends. It lives in the
# Celery broker database, next to the heartbeats, because Clear Cache flushes
# the Django cache database and would delete it mid-scan.
SCAN_LOCK_KEY = "smplfrm:library-scan"
# The lock expires 10 minutes after it was last renewed. A running scan
# renews it for each folder, each photo, and every MISSING_RENEW_EVERY photos
# it marks missing; each of those steps takes well under a second, so a live
# scan never loses it. A worker that crashes mid-scan cannot
# release it; the TTL frees it within 10 minutes, so a manual Rescan soon
# after a restart, or the next nightly run, is not blocked by a dead scan.
SCAN_LOCK_TIMEOUT = 600
# Marking one photo missing is one small database write, so 100 of them take
# well under a second; renewing the lock that often costs one Redis call per
# 100 rows and keeps even a very large missing set inside the TTL.
MISSING_RENEW_EVERY = 100

_lock_client: Optional[redis.Redis] = None


def scan_lock() -> Lock:
    """The library scan lock (not yet acquired).

    The Redis client is built once per process and reused, so each scan does
    not leave a connection pool behind.
    """
    global _lock_client
    if _lock_client is None:
        _lock_client = redis.Redis.from_url(settings.CELERY_BROKER_URL)
    return _lock_client.lock(SCAN_LOCK_KEY, timeout=SCAN_LOCK_TIMEOUT)


class LibraryService(TaskReportingService):
    """Service for scanning and managing image library."""

    def __init__(self) -> None:
        from smplfrm.services import (
            ImageMetadataService,
            ImageService,
            ImageTagService,
        )
        from smplfrm.services.library.tag_extractor import TagExtractor

        super().__init__(task_type=TaskType.RESCAN_LIBRARY)
        self.image_service = ImageService()
        self.image_metadata_service = ImageMetadataService()
        self.image_tag_service = ImageTagService()
        self.tag_extractor = TagExtractor()

    def scan(self, task_id=None) -> int:
        """Scan configured library directories for images and update database.

        A photo that fails is logged and skipped, and the scan goes on. If
        every photo found is skipped, the task is marked failed.

        Only one scan runs at a time. If another scan holds the scan lock, or
        a manual Rescan is already queued, this scan is skipped and logged.

        Returns:
            Number of photos skipped because they failed
        """

        lock = scan_lock()
        if not lock.acquire(blocking=False):
            logger.info("Library scan skipped: another scan is already running.")
            self._skip_requested_task(task_id)
            return 0
        try:
            return self._scan(task_id, lock)
        finally:
            try:
                lock.release()
            except LockError:
                logger.warning(
                    "Library scan lock expired before the scan ended; "
                    "another scan may have started meanwhile."
                )

    def _skip_requested_task(self, task_id) -> None:
        """Mark a requested scan's task failed when the scan is skipped.

        A manual Rescan creates its task before the scan runs. Without this,
        a skipped one would stay pending in the Tasks tab.
        """
        if task_id is None:
            return
        try:
            task = self.task_service.read(task_id)
        except Exception:
            return
        self.task_service.fail(
            task, "Skipped: another library scan was already running."
        )

    def _fail_abandoned_tasks(self) -> None:
        """Mark running rescan tasks left by a crashed worker as failed.

        Called while holding the scan lock, so no live scan owns them. A
        running row left behind would otherwise block every later scan,
        manual or scheduled, since only one task of a type may run at once.
        """
        abandoned = self.task_service.list(
            task_type=self.task_type, status=Status.RUNNING, deleted=False
        )
        for task in abandoned:
            logger.warning(
                "Marking rescan task %s failed: its scan stopped without finishing.",
                task.external_id,
            )
            self.task_service.fail(
                task, "The scan stopped before it finished, for example on a restart."
            )

    def _scan(self, task_id: Optional[str], lock: Lock) -> int:
        logger.info(f"BASE DIR: {BASE_DIR}")
        current_dir = os.path.abspath(os.path.join(os.path.dirname(__file__)))
        logger.info(f"{current_dir}")
        valid_image_ids: List[str] = []

        # Count total files first for progress reporting
        total_files = 0
        for asset_dir in settings.SMPL_FRM_LIBRARY_DIRS:
            for dirpath, subdirs, filenames in os.walk(asset_dir):
                lock.reacquire()
                for filename in filenames:
                    if self._is_image_file(filename):
                        total_files += 1

        self._fail_abandoned_tasks()
        try:
            self.initiate_task(task_id, total_files)
        except IntegrityError:
            # A manual Rescan is queued and will do the scan.
            logger.info("Library scan skipped: a rescan task is already pending.")
            return 0

        if total_files == 0 and self.image_service.list(deleted=False).exists():
            # Finding nothing where photos were shown before usually means the
            # folder is not mounted or not readable right now. Marking every
            # photo missing would empty the frame until the next good scan, so
            # nothing is hidden and the task fails instead. A new, empty
            # library has no shown photos and still completes.
            logger.warning(
                "Library scan found no photos in %d library folder(s) while "
                "photos are shown; no photo was hidden. Check that the "
                "library is mounted.",
                len(settings.SMPL_FRM_LIBRARY_DIRS),
            )
            self.fail_task("No photos found; the library may not be mounted.")
            return 0

        try:
            processed = 0
            skipped = 0
            for asset_dir in settings.SMPL_FRM_LIBRARY_DIRS:
                logger.info(f"Scanning dir: {asset_dir}")
                image_count = 0
                images_created = 0

                for dirpath, subdirs, filenames in os.walk(asset_dir):
                    lock.reacquire()
                    for filename in filenames:
                        if self._is_image_file(filename):
                            lock.reacquire()
                            file_path = os.path.join(dirpath, filename)
                            logger.info(
                                f"Found image with filename: {filename} and path: {file_path}"
                            )
                            image_count += 1

                            existing_image = (
                                self.image_service.read_by_file_name_and_file_path(
                                    filename, file_path
                                )
                            )
                            if existing_image:
                                # The file is on disk, so it is not marked
                                # missing. If its work fails below, the
                                # savepoint keeps its current state: a shown
                                # photo stays shown, a hidden one stays hidden.
                                valid_image_ids.append(existing_image.external_id)

                            # Only this photo's work is caught here. Errors
                            # that stop the whole scan, such as a lost database
                            # connection, still fail the task.
                            try:
                                with transaction.atomic():
                                    created_image = self._save_image(
                                        existing_image, filename, file_path
                                    )
                            except OperationalError, InterfaceError:
                                raise
                            except Exception:
                                skipped += 1
                                logger.exception("Skipped image %s", file_path)
                            else:
                                if created_image:
                                    images_created += 1
                                    valid_image_ids.append(created_image.external_id)

                            processed += 1
                            self.report_task(processed)

                logger.info(
                    f"found {image_count} image(s) and created {images_created} images(s)"
                )

            self._mark_missing_images_as_deleted(valid_image_ids, lock)

            if skipped:
                logger.warning(
                    "Library scan finished: %d of %d photo(s) skipped, see errors above",
                    skipped,
                    processed,
                )
            else:
                logger.info(
                    "Library scan finished: 0 of %d photo(s) skipped", processed
                )

            if skipped and skipped == processed:
                # Nothing was stored, so a "completed" task would hide it.
                self.fail_task(
                    f"All {skipped} photos were skipped. See the server log."
                )
            else:
                self.complete_task()
        except Exception as e:
            self.fail_task("Library scan operation failed", exception=e)
            raise
        return skipped

    def _save_image(
        self, existing_image: Any, filename: str, file_path: str
    ) -> Optional[Any]:
        """Store one image and its metadata.

        Args:
            existing_image: Stored image for this file, or None
            filename: Name of the image file
            file_path: Path to the image file

        Returns:
            The new image when one was created, otherwise None
        """
        if existing_image:
            if existing_image.deleted:
                existing_image.deleted = False
                existing_image.save()
            self.save_image_meta(existing_image)
            return None

        created_image = self.image_service.create(
            {"name": filename, "file_path": file_path, "file_name": filename}
        )
        self.save_image_meta(created_image)
        return created_image

    def _is_image_file(self, filename: str) -> bool:
        """Return whether the file's extension is a configured image format.

        Extensions match case-insensitively: SMPL_FRM_IMAGE_FORMATS entries
        are lower-cased when settings load, so ``.JPG`` matches ``jpg``.
        """
        file_ext = self._get_file_extension(filename).lower()
        return bool(file_ext) and file_ext in settings.SMPL_FRM_IMAGE_FORMATS

    def _get_file_extension(self, filename: str) -> str:
        """Extract file extension from filename.

        Args:
            filename: Name of the file

        Returns:
            File extension or empty string if not found
        """
        try:
            return filename.rsplit(".", 1)[1]
        except IndexError:
            logger.warning(
                f"Unable to parse file extension for file with name: {filename}"
            )
            return ""

    def _mark_missing_images_as_deleted(
        self, valid_image_ids: List[str], lock: Lock
    ) -> None:
        """Mark images as deleted if they weren't found in the scan.

        Args:
            valid_image_ids: List of image IDs found during scan
            lock: The held scan lock, renewed as rows are written
        """
        all_images = self.image_service.list().exclude(external_id__in=valid_image_ids)
        for count, image in enumerate(all_images.iterator(), start=1):
            if count % MISSING_RENEW_EVERY == 0:
                lock.reacquire()
            image.deleted = True
            image.save()

    def save_image_meta(self, image: Any) -> None:
        """Extract and save image metadata, then the image's embedded tags.

        Args:
            image: Image instance to extract metadata for
        """
        from smplfrm.models import ImageMetadata

        tag_dict = self._extract_metadata(image.file_path)
        image_meta = {
            "image": image,
            "exif": tag_dict,
        }

        try:
            existing_meta = image.meta
        except ImageMetadata.DoesNotExist:
            self.image_metadata_service.create(image_meta)
        else:
            existing_meta.exif = image_meta["exif"]
            self.image_metadata_service.update(existing_meta)

        self.save_image_tags(image)

    def save_image_tags(self, image: Any) -> None:
        """Read the image's embedded tags and store them.

        TagExtractor never raises for unreadable metadata, so a file with
        broken tags is still ingested.

        Args:
            image: Image instance to extract tags for
        """
        self.image_tag_service.sync(image, self.tag_extractor.extract(image.file_path))

    def _extract_metadata(self, image_path: str) -> Dict[str, Any]:
        """Extract EXIF metadata from an image file.

        Args:
            image_path: Path to the image file

        Returns:
            Dictionary of EXIF tags and values
        """
        tag_dict = {}
        with PIL_Image.open(image_path) as img_pil:
            exif_data = img_pil.getexif()

            for k, v in exif_data.items():
                try:
                    tag_dict[TAGS.get(k, k)] = self._cast_to_json_compatible(v)
                except Exception as e:
                    logger.warning(
                        f"Failed to parse all metadata for image: {image_path}, error: {e}"
                    )

            # Cameras store the capture dates in the Exif sub-IFD, which
            # getexif() does not list. Only these two tags are copied up.
            try:
                exif_ifd = exif_data.get_ifd(IFD.Exif)
                for k in (Base.DateTimeOriginal, Base.DateTimeDigitized):
                    if k in exif_ifd:
                        tag_dict[TAGS[k]] = self._cast_to_json_compatible(exif_ifd[k])
            except Exception as e:
                logger.warning(
                    f"Failed to read EXIF dates for image: {image_path}, error: {e}"
                )
        return tag_dict

    def _cast_to_json_compatible(self, value: Any) -> Any:
        """Convert EXIF values to JSON-compatible types.

        Args:
            value: EXIF value to convert

        Returns:
            JSON-compatible representation of the value
        """
        from math import isfinite

        if isinstance(value, TiffImagePlugin.IFDRational):
            value = float(value)
        if isinstance(value, float) and not isfinite(value):
            return None
        if isinstance(value, tuple):
            return [self._cast_to_json_compatible(t) for t in value]
        if isinstance(value, bytes):
            return value.decode(errors="replace")
        if isinstance(value, dict):
            return {k: self._cast_to_json_compatible(v) for k, v in value.items()}
        return value
