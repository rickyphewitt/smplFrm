from django.db import models

from smplfrm.models.base import ModelBase


class LibraryFilter(ModelBase):
    """A named set of rules over library images.

    A config shows a filter's photos by linking it (``Config.library_filter``).
    """

    name = models.CharField(max_length=100)
    description = models.CharField(max_length=200, blank=True, default="")

    class JSONAPIMeta:
        # The resource type a relationship to a filter names.
        resource_name = "library_filters"

    class Meta:
        db_table = "library_filter"
        constraints = [
            # Only live filters reserve a name, so a deleted filter's name
            # can be used again.
            models.UniqueConstraint(
                fields=["name"],
                condition=models.Q(deleted=False),
                name="uniq_library_filter_name",
            ),
        ]
