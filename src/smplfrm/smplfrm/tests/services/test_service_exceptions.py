"""The frame, frame group and config errors sit on the shared service
error kinds and keep the codes and texts the API has always sent."""

from django.test import SimpleTestCase

from smplfrm.services.config_service import (
    CONFIG_LIMIT,
    ConfigInUse,
    ConfigLimitExceeded,
    SourceConfigInvalid,
)
from smplfrm.services.exceptions import (
    InUse,
    Invalid,
    LimitExceeded,
    NameTaken,
    NotFound,
    ServiceError,
)
from smplfrm.services.frame_group_service import FrameGroupNameTaken
from smplfrm.services.frame_service import FrameNameTaken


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
        for kind in (NameTaken, InUse, NotFound, Invalid, LimitExceeded):
            with self.subTest(kind=kind.__name__):
                self.assertTrue(issubclass(kind, ServiceError))
                self.assertTrue(kind.code)
