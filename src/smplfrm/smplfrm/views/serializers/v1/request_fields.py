"""Pieces shared by the serializers that read a request body.

The routes that take a password or a setup code read their body the same way:
text must be text, nothing is trimmed behind the caller's back, and a member
the route does not use is refused.
"""

from rest_framework import serializers as drf_serializers

from smplfrm.jsonapi.exceptions import BadRequestError


class StrictTextField(drf_serializers.CharField):
    """A text field that refuses a number, where DRF's would turn it into text.

    A login with ``"password": 12345678`` is a mistake in the caller, not a
    password. Spaces are kept, so the caller decides what to do with them.
    """

    def __init__(self, **kwargs):
        kwargs.setdefault("trim_whitespace", False)
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


def check_resource_type(data, resource_type: str) -> None:
    """Refuses a document that is not of the resource type the route reads.

    Raises:
        BadRequestError: the ``type`` is missing or is another type
    """
    if data.get("type") != resource_type:
        raise BadRequestError(
            detail=f"The resource type must be {resource_type}.",
            code="validation_error",
            pointer="/data/type",
        )


def reject_unknown_members(data, allowed: set) -> None:
    """Refuses a document with a member the route does not use.

    The members are the attributes, the relationships, ``id`` and ``type`` of
    the document after it was parsed.

    Raises:
        BadRequestError: a member that is not in ``allowed`` was sent
    """
    for name in data:
        if name not in allowed:
            pointer = "/data/id" if name == "id" else f"/data/attributes/{name}"
            raise BadRequestError(
                detail="Unknown attribute.",
                code="validation_error",
                pointer=pointer,
            )
