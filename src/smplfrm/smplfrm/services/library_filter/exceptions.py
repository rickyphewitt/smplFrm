"""Domain errors raised by the library filter services.

Each error sits on one of the shared service error kinds and keeps its own
stable ``code`` and client-safe ``detail``; views turn them into JSON:API
error responses. ``LibraryFilterError`` stays the common base, so callers
can still catch every library filter error at once.
"""

from smplfrm.services.exceptions import (
    InUse,
    Invalid,
    NameTaken,
    NotFound,
    ServiceError,
)


class LibraryFilterError(ServiceError):
    """Base class for library filter domain errors."""

    code = "library_filter_error"
    detail = "The library filter request is invalid"


class LibraryFilterNotFound(LibraryFilterError, NotFound):
    code = "library_filter_not_found"
    detail = "Library filter not found"


class LibraryFilterRequired(LibraryFilterError, Invalid):
    code = "library_filter_required"
    detail = "A rule must reference a library filter"


class LibraryFilterImmutable(LibraryFilterError, Invalid):
    code = "library_filter_immutable"
    detail = "A rule cannot be moved to a different library filter"


class UniqueName(LibraryFilterError, NameTaken):
    code = "unique_name"
    detail = "A library filter with this name already exists"


class LibraryFilterInUse(LibraryFilterError, InUse):
    """A filter cannot be deleted while a config links it. Turning that
    config's filtering switch off does not release it: the link is kept."""

    code = "library_filter_in_use"
    detail = "A configuration uses this library filter."

    def __init__(self, config_names=()):
        # The detail names the configs that link the filter, so the caller
        # knows which ones to change.
        names = ", ".join(config_names)
        super().__init__(
            f"{self.detail} Remove it from these configurations first: {names}"
            if names
            else None
        )


class LibraryFilterInvalid(LibraryFilterError, Invalid):
    code = "library_filter_invalid"
    detail = "library_filter names no library filter"


class RuleRequired(LibraryFilterError, Invalid):
    code = "rule_required"
    detail = "A library filter needs at least one rule before it can be active"


class DuplicateRule(LibraryFilterError, NameTaken):
    """The filter already has a rule for the tag; like a taken name, the
    tag can appear only once per filter."""

    code = "duplicate_rule"
    detail = "This library filter already has a rule for that tag"


class TagRequired(LibraryFilterError, Invalid):
    code = "tag_required"
    detail = "A tag rule must reference a tag"


class TagNotFound(LibraryFilterError, NotFound):
    code = "tag_not_found"
    detail = "Tag not found"


class UnknownRuleType(LibraryFilterError, Invalid):
    code = "unknown_rule_type"
    detail = "Unknown library filter rule type"


class TypeMismatch(LibraryFilterError, Invalid):
    code = "type_mismatch"
    detail = "A rule's type cannot be changed"
