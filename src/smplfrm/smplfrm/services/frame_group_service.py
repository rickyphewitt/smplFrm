"""Frame groups: a name and the config every frame in the group shows.

Membership is written only through each frame's own ``group``, so a frame
can never end up in two groups. Deleting a group is a hard delete: its
frames become ungrouped, and so show the active config, in the same
transaction.
"""

from typing import Optional

from django.db import IntegrityError, transaction
from django.db.models import Prefetch, QuerySet

from smplfrm.models import Config, Frame, FrameGroup
from smplfrm.services.frame_service import FrameService


class FrameGroupNameTaken(Exception):
    code = "frame_group_name_taken"
    detail = "Another frame group already uses this name"


def _is_name_clash(error: IntegrityError) -> bool:
    """Whether a save failed on the unique group name, not on another
    constraint such as a config deleted meanwhile. The message is
    SQLite's, the only database smplFrm supports."""
    return "frame_group.name" in str(error)


class FrameGroupService:
    def list_for_api(self) -> QuerySet[FrameGroup]:
        """Groups by name, with their config and live frames loaded."""
        return (
            FrameGroup.objects.select_related("config")
            .prefetch_related(
                Prefetch(
                    "frames",
                    queryset=Frame.objects.filter(deleted=False).order_by("name"),
                )
            )
            .order_by("name", "pk")
        )

    def _for_api(self, ext_id: str) -> FrameGroup:
        return self.list_for_api().get(external_id=ext_id)

    def read(self, ext_id: Optional[str]) -> Optional[FrameGroup]:
        """The group with this external id, or None when there is none."""
        if not ext_id:
            return None
        return FrameGroup.objects.filter(external_id=ext_id).first()

    def create(self, name: str, config: Config) -> FrameGroup:
        """Create a group showing ``config``.

        Raises:
            FrameGroupNameTaken: another group has this name
        """
        try:
            with transaction.atomic():
                group = FrameGroup.objects.create(name=name, config=config)
        except IntegrityError as e:
            if _is_name_clash(e):
                raise FrameGroupNameTaken()
            raise
        return self._for_api(group.external_id)

    def replace(self, group: FrameGroup, name: str, config: Config) -> FrameGroup:
        """Rename a group and set its config (complete PUT).

        The group's frames are not cached with their config, only with the
        group id, so they pick up the new config on their next request.

        Raises:
            FrameGroupNameTaken: another group has this name
        """
        group.name = name
        group.config = config
        try:
            with transaction.atomic():
                group.save()
        except IntegrityError as e:
            if _is_name_clash(e):
                raise FrameGroupNameTaken()
            raise
        return self._for_api(group.external_id)

    def delete(self, group: FrameGroup) -> None:
        """Hard-delete a group; its frames become ungrouped first, in the
        same transaction, and their cached copies are dropped."""
        frames = list(Frame.objects.filter(group=group))
        with transaction.atomic():
            Frame.objects.filter(group=group).update(group=None)
            group.delete()
        for frame in frames:
            FrameService.forget(frame)
