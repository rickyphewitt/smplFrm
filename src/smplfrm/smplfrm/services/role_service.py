"""Roles: the groups that say what a user may do, each with a public id.

A role is a Django group with a ``Role`` row beside it (see ``accounts.Role``).
Only the names in ``ROLE_NAMES`` are roles; a group with another name grants
nothing and is neither listed nor shown. The names are fixed in code, so roles
are read here and never made or removed through the API.
"""

from typing import Any, Dict

from accounts.models import Role
from django.contrib.auth.models import Group
from django.db.models import QuerySet

from smplfrm.services.base_service import BaseService

ADMIN_ROLE = "admin"
# Every role a user can hold, by group name. A group that is not listed here
# grants nothing and is not shown.
ROLE_NAMES = (ADMIN_ROLE,)


class RoleService(BaseService):
    """Reads roles, and makes sure a role has its group and its public id."""

    def create(self, data: Dict[str, Any]) -> Role:
        """The role with this ``name``, made with its group when it is missing.

        Safe to call again: it returns the role that exists.

        Raises:
            ValueError: the name is not one of ``ROLE_NAMES``
        """
        name = data["name"]
        if name not in ROLE_NAMES:
            raise ValueError(f"{name!r} is not a role")
        group, _ = Group.objects.get_or_create(name=name)
        role, _ = Role.objects.get_or_create(group=group)
        return role

    def read(self, ext_id: str, deleted: bool = False) -> Role:
        """The role with this public id (``deleted`` is unused: roles are never
        flagged).

        Raises:
            Role.DoesNotExist: no role matches
        """
        return Role.objects.get(external_id=ext_id, group__name__in=ROLE_NAMES)

    def list(self, **kwargs) -> QuerySet[Role]:
        """Roles matching ``kwargs``, by name."""
        return (
            Role.objects.filter(group__name__in=ROLE_NAMES, **kwargs)
            .select_related("group")
            .order_by("group__name")
        )

    def update(self, entity: Role) -> Role:
        entity.save()
        return entity

    def delete(self, ext_id: str) -> None:
        raise NotImplementedError("Roles are fixed in code and are not removed")

    def destroy(self, ext_id: str) -> None:
        raise NotImplementedError("Roles are fixed in code and are not removed")
