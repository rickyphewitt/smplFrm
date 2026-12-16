from typing import Any, Dict

from django.db.models import QuerySet

from smplfrm.models import LibraryFilterSettings
from smplfrm.services.base_service import BaseService

from .exceptions import FilterNotChosen, RuleRequired


class LibraryFilterSettingsService(BaseService):
    """Service for the filtering switch.

    The switch is not stored: filtering is on when the active config links a
    library filter. The single settings row only gives the switch its API id.
    It is created by a data migration and cannot be created or deleted
    through this service; get() recreates it if it is ever missing.
    """

    def get(self) -> LibraryFilterSettings:
        """Return the settings row.

        Returns:
            The LibraryFilterSettings singleton
        """
        settings = (
            LibraryFilterSettings.objects.filter(deleted=False).order_by("id").first()
        )
        if settings is None:
            settings = LibraryFilterSettings.objects.create()
        return settings

    @staticmethod
    def is_enabled() -> bool:
        """Whether the active config links a library filter."""
        from smplfrm.services.config_service import ConfigService

        return ConfigService().load_config().library_filter_id is not None

    def set_enabled(
        self, settings: LibraryFilterSettings, enabled: bool
    ) -> LibraryFilterSettings:
        """Turn library filtering on or off for the active config.

        Off unlinks the filter and remembers it; on links the remembered
        filter again.

        Args:
            settings: The settings row
            enabled: New value

        Returns:
            The settings row

        Raises:
            FilterNotChosen: on, with no filter to bring back
            RuleRequired: on, and the filter to bring back has no live rules
        """
        from smplfrm.services.config_service import ConfigService
        from smplfrm.services.library_filter import LibraryFilterService

        config = ConfigService().load_config()
        if not enabled:
            if config.library_filter_id is not None:
                config.library_filter = None
                config.save()
            return settings
        if config.library_filter_id is not None:
            return settings
        remembered = config.last_library_filter
        if remembered is None or remembered.deleted:
            raise FilterNotChosen()
        if not LibraryFilterService().has_live_rules(remembered):
            raise RuleRequired()
        config.library_filter = remembered
        config.save()
        return settings

    def create(self, data: Dict[str, Any]) -> LibraryFilterSettings:
        raise NotImplementedError("Library filter settings is a single migrated row")

    def read(self, ext_id: str, deleted: bool = False) -> LibraryFilterSettings:
        """Retrieve the settings row by external ID.

        Args:
            ext_id: External identifier
            deleted: Whether to include soft-deleted records

        Returns:
            LibraryFilterSettings instance
        """
        return LibraryFilterSettings.objects.get(external_id=ext_id, deleted=deleted)

    def list(self, **kwargs) -> QuerySet[LibraryFilterSettings]:
        """List settings rows (one in practice).

        Args:
            **kwargs: Filter parameters

        Returns:
            QuerySet of non-deleted LibraryFilterSettings, ordered by id
        """
        return LibraryFilterSettings.objects.filter(deleted=False, **kwargs).order_by(
            "id"
        )

    def update(self, entity: LibraryFilterSettings) -> LibraryFilterSettings:
        """Persist the settings row.

        Args:
            entity: Settings row to save

        Returns:
            The saved settings row
        """
        entity.save()
        return entity

    def delete(self, ext_id: str) -> None:
        raise NotImplementedError("Library filter settings cannot be deleted")

    def destroy(self, ext_id: str) -> None:
        raise NotImplementedError("Library filter settings cannot be deleted")
