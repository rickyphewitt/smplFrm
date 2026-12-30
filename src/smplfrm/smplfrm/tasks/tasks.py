import logging

from celery import shared_task, signals
from django.core.management import call_command

from smplfrm.celery import app
from smplfrm.services import (
    CacheService,
    ImageManipulationService,
    ImageService,
    LibraryService,
)
from smplfrm.services.frame_settings_resolver import FrameSettingsResolver
from smplfrm.services.session_service import SessionService
from smplfrm.services.task_service import TaskService

logger = logging.getLogger(__name__)


@signals.worker_ready.connect
@app.task(name="scan_library")
def scan_library(task_id=None, **kwargs):
    return LibraryService().scan(task_id=task_id)


@signals.worker_ready.connect
@app.task(name="reset_image_count")
def reset_image_counts(task_id=None, **kwargs):
    ImageService().reset_all_view_count(task_id=task_id)


@signals.worker_ready.connect
@app.task(name="clear_cache")
def clear_cache(task_id=None, **kwargs):
    CacheService().clear(task_id=task_id)


@shared_task(name="clear_old_tasks")
def clear_old_tasks():
    TaskService().clear_old_tasks()


@shared_task(name="clear_expired_sessions")
def clear_expired_sessions():
    """Deletes the rows of ended sessions.

    A session that is idle too long or past its hard stop is already refused
    when presented, so this only keeps the tables small. Django's own session
    table, which holds the Spotify sign-in state, is cleaned too.
    """
    call_command("clearsessions")
    SessionService().clear_expired()


def cache_images(images_ext_ids: list, height: str, width: str, config_id: str = None):
    """
    Cache images if not already cached
    :param images_ext_ids: List of image external IDs
    :param height: Target height for cached images
    :param width: Target width for cached images
    :param config_id: External id of the config the asking frame shows; its
        library filter and fill mode apply. None means the active config
    """
    if not images_ext_ids or not height or not width:
        return

    result = ImageManipulationService.validate_dimensions(str(width), str(height))
    if result[0] is None:
        logger.warning("cache_images called with invalid dimensions: %s", result[1])
        return

    cache_service = CacheService()
    image_manipulation = ImageManipulationService()
    image_service = ImageService()
    config = FrameSettingsResolver().for_config_id(config_id)

    images = image_service.visible_queryset(config).filter(
        external_id__in=images_ext_ids
    )

    hidden = set(images_ext_ids) - set(images.values_list("external_id", flat=True))
    if hidden:
        logger.debug(
            "cache_images skipping %d image(s) that are deleted or hidden by the "
            "library filter: %s",
            len(hidden),
            sorted(hidden),
        )

    for image in images:
        cache_key = cache_service.get_image_cache_key(
            image.external_id, height, width, config.image_fill_mode
        )
        cached_image = cache_service.read(cache_key=cache_key)
        if cached_image is None:
            cached_image = image_manipulation.display(
                image, int(height), int(width), config.image_fill_mode
            )
            cache_service.upsert(cache_key=cache_key, cache_data=cached_image)


@shared_task()
def cache_images_task(images_ext_ids=None, height=None, width=None, config_id=None):
    logger.info("Running Cache Images Task")
    cache_images(images_ext_ids, height, width, config_id)
