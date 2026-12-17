from smplfrm.models.base import ModelBase


class LibraryFilterSettings(ModelBase):
    """Single row that keeps the filtering switch's API id.

    The switch itself is not stored here: filtering is on when the active
    config links a library filter. The row is created by a data migration.
    """

    class Meta:
        db_table = "library_filter_settings"
