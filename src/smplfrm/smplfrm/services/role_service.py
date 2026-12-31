"""Roles: what a user may do, each with a public id.

A role is a row of ``accounts.Role`` and a user holds roles through
``User.roles``. Only the names in ``ROLE_NAMES`` are roles. The names are fixed
in code, so roles are read here and never made or removed through the API.
"""

from typing import Any, Dict

from accounts.models import Role
from django.db.models import QuerySet

from smplfrm.services.base_service import BaseService

ADMIN_ROLE = "admin"
# Every role a user can hold, by name. A row with another name grants nothing
# and is neither listed nor shown.
ROLE_NAMES = (ADMIN_ROLE,)


class RoleService(BaseService):
    """Reads roles, and makes sure a role exists."""

    def create(self, data: Dict[str, Any]) -> Role:
        """The role with this ``name``, made when it is missing.

        Safe to call again: it returns the role that exists.

        Raises:
            ValueError: the name is not one of ``ROLE_NAMES``
        """
        name = data["name"]
        if name not in ROLE_NAMES:
            raise ValueError(f"{name!r} is not a role")
        role, _ = Role.objects.get_or_create(name=name)
        return role

    def read(self, ext_id: str, deleted: bool = False) -> Role:
        """The role with this public id (``deleted`` is unused: roles are never
        flagged).

        Raises:
            Role.DoesNotExist: no role matches
        """
        return Role.objects.get(external_id=ext_id, name__in=ROLE_NAMES)

    def list(self, **kwargs) -> QuerySet[Role]:
        """Roles matching ``kwargs``, by name."""
        return Role.objects.filter(name__in=ROLE_NAMES, **kwargs).order_by("name")

    def update(self, entity: Role) -> Role:
        entity.save()
        return entity

    def delete(self, ext_id: str) -> None:
        raise NotImplementedError("Roles are fixed in code and are not removed")

    def destroy(self, ext_id: str) -> None:
        raise NotImplementedError("Roles are fixed in code and are not removed")
