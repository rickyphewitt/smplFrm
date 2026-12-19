"""Service for managing image cache preload tasks.

Handles admission control, work deduplication, and task dispatch
for asynchronous cache preloading operations.
"""

import hashlib
import logging
from typing import List, Optional

from smplfrm.celery import app
from smplfrm.models import Config, Task
from smplfrm.models.task import TaskType, Status
from smplfrm.services.cache_service import CacheService
from smplfrm.services.exceptions import Conflict
from smplfrm.services.frame_settings_resolver import FrameSettingsResolver
from smplfrm.services.image_service import ImageService

logger = logging.getLogger(__name__)


class PreloadConflict(Conflict):
    """Raised when preload request conflicts with existing work or capacity.

    Each raise names its own code, so one class covers both the duplicate
    in-flight case and the full-capacity case.
    """

    def __init__(self, code: str, detail: str):
        self.code = code
        super().__init__(detail)


class PreloadService:
    """Service for preload task admission and dispatch."""

    MAX_NON_TERMINAL_TASKS = 5

    # Preload runs unattended at roughly one task per five photos displayed,
    # which is ~576 rows per day per client at the default 30s refresh
    # interval. Retaining 10 fills two pages of the Tasks tab at the page
    # size of 5: enough history to confirm preloading is working, few enough
    # that manually started tasks stay within reach.
    MAX_RETAINED_TASKS = 10

    TERMINAL_STATUSES = (Status.COMPLETED, Status.FAILED)

    def __init__(self):
        self.cache_service = CacheService()

    def create_preload_task(
        self,
        image_ids: List[str],
        width: int,
        height: int,
        config: Optional[Config] = None,
    ) -> Optional[Task]:
        """Create and dispatch a preload task for the given image batch.

        Args:
            image_ids: List of image external IDs to preload
            width: Viewport width in pixels
            height: Viewport height in pixels
            config: The config the asking frame shows; its library filter
                and fill mode apply. None means the active config

        Returns:
            Created Task instance, or None if all images already cached

        Raises:
            PreloadConflict: If work is already in-flight or capacity exceeded
        """
        if config is None:
            config = FrameSettingsResolver().for_frame(None)
        # Keep only images that exist, are live, and are allowed by the
        # library filter. Hidden ids are dropped, never cached.
        valid_images = list(
            ImageService()
            .visible_queryset(config)
            .filter(external_id__in=image_ids)
            .values_list("external_id", flat=True)
        )

        skipped = len(set(image_ids)) - len(valid_images)
        if skipped:
            logger.debug(
                "Preload skipping %d image(s) that are unknown, deleted, or hidden "
                "by the library filter",
                skipped,
            )

        if not valid_images:
            return None

        # Check if all images are already cached
        all_cached = True
        for image_id in valid_images:
            cache_key = self.cache_service.get_image_cache_key(
                image_id, str(height), str(width), config.image_fill_mode
            )
            if self.cache_service.read(cache_key) is None:
                all_cached = False
                break

        if all_cached:
            logger.debug(
                "All images in batch already cached, skipping preload task creation"
            )
            return None

        # Compute work fingerprint for deduplication
        fingerprint = self._compute_fingerprint(
            valid_images, width, height, config.external_id
        )

        # Check for duplicate in-flight work
        duplicate_task = Task.objects.filter(
            task_type=TaskType.PRELOAD_IMAGE_CACHE,
            status__in=[Status.PENDING, Status.RUNNING],
            payload__fingerprint=fingerprint,
            deleted=False,
        ).first()

        if duplicate_task:
            raise PreloadConflict(
                code="preload_already_in_progress",
                detail="A preload task is already in progress",
            )

        # Check capacity (max 5 non-terminal preload tasks)
        non_terminal_count = Task.objects.filter(
            task_type=TaskType.PRELOAD_IMAGE_CACHE,
            status__in=[Status.PENDING, Status.RUNNING],
            deleted=False,
        ).count()

        if non_terminal_count >= self.MAX_NON_TERMINAL_TASKS:
            raise PreloadConflict(
                code="preload_capacity_exceeded",
                detail="Maximum concurrent preload tasks reached",
            )

        # Create task with execution payload
        payload = {
            "width": width,
            "height": height,
            "image_ids": valid_images,
            "fingerprint": fingerprint,
            # The worker renders with this config's filter and fill mode.
            "config": config.external_id,
        }

        task = Task.objects.create(
            task_type=TaskType.PRELOAD_IMAGE_CACHE, payload=payload
        )

        # Dispatch to Celery worker
        app.send_task("preload_image_cache", kwargs={"task_id": task.external_id})

        logger.info(
            f"Created preload task {task.external_id} for {len(valid_images)} images"
        )

        try:
            self._trim_retained_tasks()
        except Exception as e:
            # Retention is housekeeping. The row exists and has been dispatched
            # to a worker, so a trim failure must not turn a successful
            # admission into an error response.
            logger.error(f"Preload task retention trim failed: {e}", exc_info=True)

        return task

    def _trim_retained_tasks(self) -> int:
        """Hard-delete preload tasks beyond the retention cap.

        Keeps the newest MAX_RETAINED_TASKS visible (non-soft-deleted) preload
        tasks and removes every other preload task that has reached a terminal
        status. Rows still pending or running are never removed: a worker reads
        its own row on each image to detect cancellation and to report progress.

        Returns:
            Number of rows deleted
        """
        preload_tasks = Task.objects.filter(task_type=TaskType.PRELOAD_IMAGE_CACHE)

        # Materialised because the slice makes the queryset unusable in delete().
        # Ordered by id as well as created so rows sharing a timestamp rank
        # deterministically.
        keep_ids = list(
            preload_tasks.filter(deleted=False)
            .order_by("-created", "-id")
            .values_list("id", flat=True)[: self.MAX_RETAINED_TASKS]
        )

        deleted_count, _ = (
            preload_tasks.filter(status__in=self.TERMINAL_STATUSES)
            .exclude(id__in=keep_ids)
            .delete()
        )

        if deleted_count:
            logger.debug(f"Trimmed {deleted_count} preload tasks beyond retention cap")

        return deleted_count

    def _compute_fingerprint(
        self, image_ids: List[str], width: int, height: int, config_id: str = ""
    ) -> str:
        """Compute deterministic fingerprint for work deduplication.

        Args:
            image_ids: Ordered list of image external IDs
            width: Viewport width
            height: Viewport height
            config_id: External id of the config rendering the batch, so two
                configs with different fill modes are not taken as one job

        Returns:
            SHA256 hex digest of the work signature
        """
        # Create a signature that preserves order and includes dimensions
        signature = f"{','.join(image_ids)}|{width}|{height}|{config_id}"
        return hashlib.sha256(signature.encode()).hexdigest()
