"""Tests for the X-Smplfrm-Display status header and its log line.

The frame sends a short status string (wake lock, fallback video,
fullscreen, visibility) on its image requests. The server keeps only known
keys and values, and logs one INFO line per display when the status
changes, so an owner can see why a screen went to sleep.
"""

import json
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase

from smplfrm.middleware import display_status
from smplfrm.middleware.display_status import (
    DisplayStatusMiddleware,
    display_key,
    record_display_status,
)
from smplfrm.services.display_status_header import (
    ALLOWED_VALUES,
    HEADER,
    MAX_HEADER_LENGTH,
    parse_display_status,
)

FULL = (
    "secure_context=0;wake_lock_api=0;lock=none;video=playing;"
    "video_time=advancing;video_muted=0;video_loop=manual;video_visible=1;"
    "video_pip=0;fullscreen=1;standalone=browser;"
    "visibility=visible;gesture_age=42"
)
# tests/fixtures/ at the repository root, next to tests/javascript/.
CONTRACT_PATH = (
    Path(__file__).resolve().parents[5] / "tests" / "fixtures" / "display_status.json"
)
IPAD_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari/605.1.15"


class TestParseDisplayStatus(SimpleTestCase):
    def test_full_status_is_kept_in_fixed_key_order(self):
        shuffled = ";".join(reversed(FULL.split(";")))
        self.assertEqual(parse_display_status(shuffled), FULL)

    def test_unknown_keys_are_dropped(self):
        self.assertEqual(
            parse_display_status("lock=held;evil=1;fullscreen=0"),
            "lock=held;fullscreen=0",
        )

    def test_values_outside_the_allow_list_are_dropped(self):
        for raw in (
            "lock=stolen",
            "lock=refused:Not Allowed",
            "lock=refused:<script>",
            "video=error:abc",
            "video=blocked:",
            "fullscreen=yes",
            "standalone=kiosk",
            "visibility=prerender",
            "gesture_age=-1",
            "gesture_age=12345678",
            "video_time=fast",
            "video_muted=yes",
            "video_loop=native",
            "video_visible=2",
            "video=error:5",
            "video_pip=-1",
            "video_pip=12345678",
        ):
            with self.subTest(raw=raw):
                self.assertIsNone(parse_display_status(raw))

    def test_error_names_and_codes_are_accepted(self):
        self.assertEqual(
            parse_display_status("lock=refused:NotAllowedError;video=error:4"),
            "lock=refused:NotAllowedError;video=error:4",
        )
        self.assertEqual(
            parse_display_status("video=blocked:NotAllowedError"),
            "video=blocked:NotAllowedError",
        )

    def test_video_fields_accept_none(self):
        self.assertEqual(
            parse_display_status("video_muted=none;video_loop=none;video_visible=none"),
            "video_muted=none;video_loop=none;video_visible=none",
        )
        self.assertEqual(
            parse_display_status("video_loop=attr"),
            "video_loop=attr",
        )

    def test_first_value_wins_for_a_repeated_key(self):
        self.assertEqual(
            parse_display_status("lock=held;lock=none"),
            "lock=held",
        )

    def test_spaces_around_pairs_are_ignored(self):
        self.assertEqual(
            parse_display_status(" lock = held ; fullscreen=1 "),
            "lock=held;fullscreen=1",
        )

    def test_empty_or_malformed_header_gives_none(self):
        for raw in ("", ";;", "lock", "=held", None):
            with self.subTest(raw=raw):
                self.assertIsNone(parse_display_status(raw))

    def test_overlong_header_is_ignored_whole(self):
        raw = FULL + ";" + "x" * MAX_HEADER_LENGTH
        self.assertIsNone(parse_display_status(raw))


class TestContractSharedWithTheFrame(SimpleTestCase):
    """The frame's tests build these same lines from the same file, so a
    field or value added on one side only fails one of the two suites."""

    contract = json.loads(CONTRACT_PATH.read_text())

    def test_allowed_keys_match_the_frame_in_order(self):
        self.assertEqual(list(ALLOWED_VALUES), self.contract["fields"])

    def test_lines_the_frame_builds_are_kept_whole(self):
        for name in ("ipad_playing", "largest_values"):
            with self.subTest(sample=name):
                line = self.contract[name]
                self.assertEqual(parse_display_status(line), line)


class TestRecordDisplayStatus(SimpleTestCase):
    def record(self, raw, ip="192.168.1.20", ua=IPAD_UA):
        with self.assertLogs(display_status.logger, level="INFO") as logs:
            display_status.logger.info("marker")
            record_display_status(raw, ip, ua)
        return logs.records[1:]

    def test_first_status_is_logged_with_ip_and_user_agent(self):
        [record] = self.record(FULL)
        message = record.getMessage()
        self.assertEqual(record.levelname, "INFO")
        self.assertTrue(message.startswith(HEADER))
        self.assertIn("ip=192.168.1.20", message)
        self.assertIn("Intel Mac OS X", message)
        self.assertIn("video=playing", message)
        self.assertIn("video_time=advancing", message)

    def test_same_status_again_is_not_logged(self):
        self.record(FULL)
        self.assertEqual(self.record(FULL), [])

    def forget_recent_line(self, ip="192.168.1.20", ua=IPAD_UA):
        """Acts as if LINE_INTERVAL_SECONDS has passed for this display."""
        cache.delete(f"{display_key(ip, ua)}:recent")

    def test_changed_status_is_logged(self):
        self.record(FULL)
        self.forget_recent_line()
        [record] = self.record(FULL.replace("video=playing", "video=paused"))
        self.assertIn("video=paused", record.getMessage())

    def test_change_right_after_a_line_waits_for_a_later_request(self):
        paused = FULL.replace("video=playing", "video=paused")
        self.record(FULL)
        self.assertEqual(self.record(paused), [])
        self.forget_recent_line()
        [record] = self.record(paused)
        self.assertIn("video=paused", record.getMessage())

    def test_lines_per_minute_are_capped_for_all_displays(self):
        with mock.patch.object(display_status, "MAX_LINES_PER_MINUTE", 2):
            logged = [self.record(FULL, ip=f"192.168.1.{n}") for n in range(30, 34)]
        self.assertEqual([len(lines) for lines in logged], [1, 1, 0, 0])
        # A skipped display stores nothing, so it is not lost for good.
        self.assertIsNone(cache.get(display_key("192.168.1.33", IPAD_UA)))

    def test_media_error_without_a_code_is_kept(self):
        [record] = self.record(FULL.replace("video=playing", "video=error:0"))
        self.assertIn("video=error:0", record.getMessage())

    def test_gesture_age_alone_is_not_a_change(self):
        # The age grows on every request; logging it each time would log
        # every request, so it rides along only when something else changes.
        self.record(FULL)
        self.assertEqual(
            self.record(FULL.replace("gesture_age=42", "gesture_age=97")),
            [],
        )

    def test_each_ip_and_user_agent_pair_is_tracked_apart(self):
        self.record(FULL)
        self.assertEqual(len(self.record(FULL, ip="192.168.1.21")), 1)
        self.assertEqual(len(self.record(FULL, ua="Other/1.0")), 1)

    def test_invalid_status_is_not_logged(self):
        self.assertEqual(self.record("evil=1"), [])

    def test_user_agent_is_escaped_and_capped(self):
        ua = "Bad\nFAKE LOG LINE " + "A" * 1000
        [record] = self.record(FULL, ua=ua)
        message = record.getMessage()
        self.assertNotIn("\n", message)
        self.assertLess(len(message), 700)

    def test_cache_failure_does_not_raise(self):
        with mock.patch.object(
            display_status.cache, "get", side_effect=ConnectionError("redis down")
        ):
            record_display_status(FULL, "192.168.1.20", IPAD_UA)


class TestDisplayStatusMiddleware(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.response = HttpResponse("ok")
        self.middleware = DisplayStatusMiddleware(lambda request: self.response)

    def test_header_is_recorded_with_remote_addr_and_user_agent(self):
        request = self.factory.get(
            "/api/v1/images",
            HTTP_X_SMPLFRM_DISPLAY=FULL,
            HTTP_USER_AGENT=IPAD_UA,
            REMOTE_ADDR="192.168.1.20",
        )
        with mock.patch.object(display_status, "record_display_status") as record:
            response = self.middleware(request)
        record.assert_called_once_with(FULL, "192.168.1.20", IPAD_UA)
        self.assertIs(response, self.response)

    def test_request_without_header_is_not_recorded(self):
        request = self.factory.get("/api/v1/images")
        with mock.patch.object(display_status, "record_display_status") as record:
            self.middleware(request)
        record.assert_not_called()

    def test_middleware_is_installed(self):
        self.assertIn(
            "smplfrm.middleware.display_status.DisplayStatusMiddleware",
            settings.MIDDLEWARE,
        )
