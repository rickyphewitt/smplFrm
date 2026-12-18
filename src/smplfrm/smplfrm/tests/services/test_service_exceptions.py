"""The frame, frame group, config, library filter and preload errors sit
on the shared service error kinds and keep the codes, texts and HTTP
statuses the API has always sent."""

from django.test import SimpleTestCase

from smplfrm.services.config_service import (
    CONFIG_LIMIT,
    ConfigInUse,
    ConfigLimitExceeded,
    SourceConfigInvalid,
)
from smplfrm.services.exceptions import (
    Conflict,
    InUse,
    Invalid,
    LimitExceeded,
    NameTaken,
    NotFound,
    ServiceError,
)
from smplfrm.services.frame_group_service import FrameGroupNameTaken
from smplfrm.services.frame_service import FrameNameTaken
from smplfrm.services.library_filter.exceptions import (
    DuplicateRule,
    LibraryFilterError,
    LibraryFilterImmutable,
    LibraryFilterInUse,
    LibraryFilterInvalid,
    LibraryFilterNotFound,
    LibraryFilterRequired,
    RuleRequired,
    TagNotFound,
    TagRequired,
    TypeMismatch,
    UniqueName,
    UnknownRuleType,
)
from smplfrm.services.preload_service import PreloadConflict
from smplfrm.views.api.v1.library_filter_errors import to_api_error

# Each library filter error with its shared kind, code, text and the HTTP
# status the API answers with.
LIBRARY_FILTER_CASES = [
    (
        LibraryFilterNotFound,
        NotFound,
        "library_filter_not_found",
        "Library filter not found",
        403,
    ),
    (
        LibraryFilterRequired,
        Invalid,
        "library_filter_required",
        "A rule must reference a library filter",
        400,
    ),
    (
        LibraryFilterImmutable,
        Invalid,
        "library_filter_immutable",
        "A rule cannot be moved to a different library filter",
        400,
    ),
    (
        UniqueName,
        NameTaken,
        "unique_name",
        "A library filter with this name already exists",
        400,
    ),
    (
        LibraryFilterInUse,
        InUse,
        "library_filter_in_use",
        "A configuration uses this library filter.",
        409,
    ),
    (
        LibraryFilterInvalid,
        Invalid,
        "library_filter_invalid",
        "library_filter names no library filter",
        400,
    ),
    (
        RuleRequired,
        Invalid,
        "rule_required",
        "A library filter needs at least one rule before it can be active",
        400,
    ),
    (
        DuplicateRule,
        NameTaken,
        "duplicate_rule",
        "This library filter already has a rule for that tag",
        400,
    ),
    (
        TagRequired,
        Invalid,
        "tag_required",
        "A tag rule must reference a tag",
        400,
    ),
    (TagNotFound, NotFound, "tag_not_found", "Tag not found", 400),
    (
        UnknownRuleType,
        Invalid,
        "unknown_rule_type",
        "Unknown library filter rule type",
        400,
    ),
    (
        TypeMismatch,
        Invalid,
        "type_mismatch",
        "A rule's type cannot be changed",
        400,
    ),
]


class TestServiceExceptions(SimpleTestCase):
    def test_each_error_keeps_its_code_and_text_on_its_kind(self):
        cases = [
            (
                FrameNameTaken,
                NameTaken,
                "frame_name_taken",
                "Another frame already uses this name",
            ),
            (
                FrameGroupNameTaken,
                NameTaken,
                "frame_group_name_taken",
                "Another frame group already uses this name",
            ),
            (
                SourceConfigInvalid,
                Invalid,
                "config_invalid",
                "source_config must name a built-in preset configuration",
            ),
            (
                ConfigLimitExceeded,
                LimitExceeded,
                "config_limit_exceeded",
                f"Configuration limit of {CONFIG_LIMIT} reached. "
                "Delete an existing configuration first.",
            ),
        ]
        for error, kind, code, detail in cases:
            with self.subTest(error=error.__name__):
                self.assertTrue(issubclass(error, kind))
                self.assertTrue(issubclass(error, ServiceError))
                self.assertEqual(error.code, code)
                self.assertEqual(error.detail, detail)
                self.assertEqual(error().detail, detail)
                self.assertEqual(str(error()), detail)

    def test_config_in_use_names_the_groups(self):
        error = ConfigInUse(["A", "B"])

        self.assertIsInstance(error, InUse)
        self.assertEqual(error.code, "config_in_use")
        self.assertEqual(
            error.detail,
            "A frame group shows this configuration. Point these groups at "
            "another configuration first: A, B",
        )

    def test_the_shared_kinds_have_codes(self):
        for kind in (NameTaken, InUse, NotFound, Invalid, LimitExceeded, Conflict):
            with self.subTest(kind=kind.__name__):
                self.assertTrue(issubclass(kind, ServiceError))
                self.assertTrue(kind.code)

    def test_library_filter_errors_keep_code_text_and_status(self):
        for error, kind, code, detail, status in LIBRARY_FILTER_CASES:
            with self.subTest(error=error.__name__):
                self.assertTrue(issubclass(error, kind))
                self.assertTrue(issubclass(error, LibraryFilterError))
                self.assertTrue(issubclass(error, ServiceError))
                instance = error()
                self.assertEqual(instance.code, code)
                self.assertEqual(instance.detail, detail)
                self.assertEqual(str(instance), detail)

                api_error = to_api_error(instance)
                self.assertEqual(api_error.status_code, status)
                if status != 403:
                    self.assertEqual(api_error.code, code)
                    self.assertEqual(str(api_error.detail), detail)

    def test_library_filter_errors_take_a_custom_detail(self):
        self.assertEqual(UniqueName("Other text").detail, "Other text")
        self.assertEqual(UniqueName().detail, UniqueName.detail)

    def test_library_filter_in_use_names_the_configs(self):
        error = LibraryFilterInUse(["A", "B"])

        self.assertEqual(error.code, "library_filter_in_use")
        self.assertEqual(
            error.detail,
            "A configuration uses this library filter. Remove it from "
            "these configurations first: A, B",
        )
        self.assertEqual(to_api_error(error).status_code, 409)

    def test_preload_conflict_keeps_the_code_it_is_given(self):
        error = PreloadConflict(
            code="preload_capacity_exceeded",
            detail="Maximum concurrent preload tasks reached",
        )

        self.assertIsInstance(error, Conflict)
        self.assertEqual(error.code, "preload_capacity_exceeded")
        self.assertEqual(error.detail, "Maximum concurrent preload tasks reached")
        self.assertEqual(str(error), "Maximum concurrent preload tasks reached")
