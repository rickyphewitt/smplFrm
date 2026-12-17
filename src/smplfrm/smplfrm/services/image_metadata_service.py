import logging
import re
from typing import Any, Dict, Optional
from datetime import datetime, timedelta
from django.db.models import QuerySet

from smplfrm.models import ImageMetadata

from .base_service import BaseService

logger = logging.getLogger(__name__)


class ImageMetadataService(BaseService):
    """Service for managing image metadata including EXIF data and date extraction."""

    def create(self, data: Dict[str, Any]) -> ImageMetadata:
        """Create image metadata with extracted date information.

        Args:
            data: Dictionary containing image and exif data

        Returns:
            Created ImageMetadata instance
        """
        date = self.extract_date(data["image"].file_path, data["exif"])
        data["taken"] = date
        return ImageMetadata.objects.create(**data)

    def read(self, ext_id: str, deleted: bool = False) -> ImageMetadata:
        """Retrieve image metadata by external ID.

        Args:
            ext_id: External identifier
            deleted: Whether to include soft-deleted records

        Returns:
            ImageMetadata instance
        """
        return ImageMetadata.objects.get(external_id=ext_id, deleted=deleted)

    def list(self, **kwargs) -> QuerySet[ImageMetadata]:
        """List image metadata with optional filtering.

        Args:
            **kwargs: Filter parameters

        Returns:
            QuerySet of ImageMetadata instances
        """
        if kwargs:
            return ImageMetadata.objects.filter(**kwargs)
        return ImageMetadata.objects.all()

    def update(self, image_meta: ImageMetadata) -> ImageMetadata:
        """Update image metadata with refreshed date information.

        Args:
            image_meta: ImageMetadata instance to update

        Returns:
            Updated ImageMetadata instance
        """
        date = self.extract_date(image_meta.image.file_path, image_meta.exif)
        image_meta.taken = date
        image_meta.save()
        return image_meta

    def delete(self, ext_id: str) -> None:
        """Soft delete image metadata by external ID.

        Args:
            ext_id: External identifier
        """
        try:
            image_meta_to_soft_delete = ImageMetadata.objects.get(
                external_id=ext_id, deleted=False
            )
        except ImageMetadata.DoesNotExist:
            return

        image_meta_to_soft_delete.deleted = True
        image_meta_to_soft_delete.save()

    def destroy(self, ext_id: str) -> None:
        """Permanently delete image metadata from the database.

        Args:
            ext_id: External identifier
        """
        try:
            image_meta_to_destroy = ImageMetadata.objects.get(external_id=ext_id)
        except ImageMetadata.DoesNotExist:
            return

        image_meta_to_destroy.delete()

    def visible_queryset(self, config=None) -> QuerySet[ImageMetadata]:
        """Return live metadata rows whose image may be served.

        Visibility comes from ImageService.visible_queryset(), so metadata
        for an image outside the config's library filter is never returned.

        Args:
            config: The config being shown; None means the active config

        Returns:
            QuerySet of ImageMetadata instances
        """
        from smplfrm.services.image_service import ImageService

        return ImageMetadata.objects.filter(
            deleted=False, image__in=ImageService().visible_queryset(config)
        )

    def read_by_image_id(self, image_ext_id: str) -> ImageMetadata:
        """Retrieve image metadata by associated image external ID.

        Args:
            image_ext_id: External ID of the associated image

        Returns:
            ImageMetadata instance
        """
        return ImageMetadata.objects.get(image__external_id=image_ext_id)

    # EXIF date tags, most trusted first: when the shutter fired, when the
    # photo was digitized, when the file was last changed by software.
    EXIF_DATE_KEYS = ("DateTimeOriginal", "DateTimeDigitized", "DateTime")

    EXIF_DATE_FORMATS = (
        "%Y:%m:%d %H:%M:%S",  # '2014:10:18 13:49:12'
        "%Y:%m:%d %H:%M:%S.%f",  # '2014:07:25 19:39:59.283'
        "%Y:%m:%d %H:%M:%S%z",  # '2014:03:19 18:15:53+00:00'
    )

    def extract_date(
        self, image_path: str, image_meta: Dict[str, Any]
    ) -> Optional[datetime]:
        """Extract the date a photo was taken.

        With "Date From File Path" on, only the YYYY/MM folder in the path is
        used. Otherwise the EXIF date tags are tried in EXIF_DATE_KEYS order,
        then the path. The file's modified time is never used.

        Args:
            image_path: File path of the image
            image_meta: EXIF metadata dictionary

        Returns:
            Parsed datetime, or None when no source has a valid date
        """
        from smplfrm.services.config_service import ConfigService

        if ConfigService().load_config().force_date_from_path:
            date = self.parse_date_from_path(image_path)
            logger.info(f"Found date {date} from path.")
            return date

        date = self.parse_date_from_meta(image_meta)
        if date is None:
            date = self.parse_date_from_path(image_path)
        if date is None:
            logger.info(f"No date found in EXIF or path for image: {image_path}")
        return date

    def parse_date_from_meta(self, image_meta: Dict[str, Any]) -> Optional[datetime]:
        """Parse the first valid EXIF date tag.

        Args:
            image_meta: EXIF metadata dictionary

        Returns:
            Parsed datetime, or None when no tag holds a valid date
        """
        for key in self.EXIF_DATE_KEYS:
            date = self.parse_exif_date(image_meta.get(key))
            if date is not None:
                return date
        return None

    def parse_exif_date(self, value: Any) -> Optional[datetime]:
        """Parse one EXIF date value.

        Blank and zero values such as '0000:00:00 00:00:00' fail every
        format, so they return None.

        Args:
            value: Raw EXIF value

        Returns:
            Parsed datetime, or None when the value is not a valid date
        """
        if not isinstance(value, str):
            return None
        value = value.strip().strip("\x00")
        for dt_format in self.EXIF_DATE_FORMATS:
            try:
                return datetime.strptime(value, dt_format)
            except ValueError as e:
                logger.debug(
                    f"Failed to parse EXIF date '{value}' with format '{dt_format}': {e}"
                )
        return None

    def parse_date_from_path(self, path: str) -> Optional[datetime]:
        """Parse date from file path using YYYY/MM pattern.

        Args:
            path: File path containing date information

        Returns:
            Parsed datetime object or None if pattern not found
        """
        match = re.search(r"([12]\d{3}/(0[1-9]|1[0-2]))", path)
        if match:
            parsed_date = datetime.strptime(match.group(0), "%Y/%m")
            # Offset from day 1 of the month for timezone handling
            parsed_date = parsed_date + timedelta(days=1, seconds=1, microseconds=999)
            return parsed_date
        return None
