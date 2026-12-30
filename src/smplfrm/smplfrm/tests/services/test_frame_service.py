"""Frame registration, credential lookup, status storage and health."""

import re
from datetime import timedelta
from pathlib import Path
from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from smplfrm.models import Frame, FrameState, FrameStatus
from smplfrm.services.frame_service import FLAG_DEFAULTS, FrameService, hash_credential
from smplfrm.tests.services.test_frame_device_type import ANDROID_TABLET, FIRE_TV

IPAD_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari/605.1.15"
PHONE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
)
PLAYING = (
    "secure_context=0;wake_lock_api=0;lock=none;video=playing;"
    "video_time=advancing;video_muted=0;video_loop=manual;video_visible=1;"
    "video_pip=0;fullscreen=1;standalone=browser;visibility=visible;gesture_age=4"
)


MAIN_JS = Path(__file__).resolve().parents[2] / "static" / "main.js"


def at(moment):
    return mock.patch("django.utils.timezone.now", return_value=moment)


def status_writes(queries, column="last_seen"):
    return [
        q
        for q in queries
        if q["sql"].startswith('UPDATE "frame_status"') and f'"{column}"' in q["sql"]
    ]


class TestRegister(TestCase):
    def test_new_frame_is_pending_with_a_status_row(self):
        frame, credential = FrameService().register(PHONE_UA, "10.0.0.5")
        frame.refresh_from_db()
        self.assertEqual(frame.current_state.state, FrameState.STATE_PENDING)
        self.assertEqual(frame.states.count(), 1)
        self.assertEqual(frame.device_type, Frame.DEVICE_PHONE)
        self.assertTrue(frame.name.startswith("Phone (Mobile Safari) "))
        self.assertEqual(frame.status.last_ip, "10.0.0.5")
        self.assertNotEqual(frame.status.external_id, frame.external_id)
        self.assertTrue(credential)

    def test_only_the_hash_of_the_credential_is_stored(self):
        frame, credential = FrameService().register(PHONE_UA, "10.0.0.5")
        frame.refresh_from_db()
        self.assertEqual(frame.credential_hash, hash_credential(credential))
        self.assertNotIn(credential, frame.credential_hash)

    def test_new_frames_get_the_flag_defaults_of_their_device_type(self):
        # Keep-awake used to run on every browser; a new frame must not turn
        # it off, whatever its device type. The iPad reads as desktop, so
        # desktop keeps touch on too; only a TV starts with touch off.
        cases = {
            "phone": (PHONE_UA, True),
            "tablet": (ANDROID_TABLET, True),
            "desktop": (IPAD_UA, True),
            "tv": (FIRE_TV, False),
            "unknown": ("", True),
        }
        for device_type, (user_agent, touch) in cases.items():
            with self.subTest(device_type):
                frame, _ = FrameService().register(user_agent, "10.0.0.5")
                frame.refresh_from_db()
                self.assertEqual(frame.device_type, device_type)
                self.assertTrue(frame.keep_awake)
                self.assertEqual(frame.touch_enabled, touch)

    def test_two_frames_from_one_browser_get_different_names(self):
        first, _ = FrameService().register(PHONE_UA, "10.0.0.5")
        second, _ = FrameService().register(PHONE_UA, "10.0.0.5")
        self.assertNotEqual(first.name, second.name)

    def test_many_frames_from_one_user_agent_get_unique_names(self):
        names = {
            FrameService().register(PHONE_UA, "10.0.0.5")[0].name for _ in range(300)
        }
        self.assertEqual(len(names), 300)
        self.assertEqual(Frame.objects.count(), 300)
        suffix = next(iter(names)).rsplit(" ", 1)[1]
        self.assertEqual(len(suffix), 6)


class TestFromCredential(TestCase):
    def test_finds_the_frame_and_then_needs_no_query(self):
        service = FrameService()
        frame, credential = service.register(PHONE_UA, "10.0.0.5")
        self.assertEqual(service.from_credential(credential).pk, frame.pk)
        with self.assertNumQueries(0):
            self.assertEqual(service.from_credential(credential).pk, frame.pk)

    def test_cached_frame_carries_its_current_state(self):
        service = FrameService()
        frame, credential = service.register(PHONE_UA, "10.0.0.5")
        state = FrameState.objects.get(frame=frame)
        service.from_credential(credential)
        with self.assertNumQueries(0):
            cached = service.from_credential(credential)
            self.assertEqual(cached.current_state.pk, state.pk)
            self.assertEqual(cached.current_state.state, FrameState.STATE_PENDING)

    def test_current_state_is_the_newest_live_row(self):
        frame, _ = FrameService().register(PHONE_UA, "10.0.0.5")
        frame = Frame.objects.get(pk=frame.pk)
        newer = FrameState.objects.create(frame=frame, state=FrameState.STATE_ACTIVE)
        FrameState.objects.create(
            frame=frame, state=FrameState.STATE_BLOCKED, deleted=True
        )
        self.assertEqual(frame.current_state.pk, newer.pk)

    def test_unknown_or_missing_credential_gives_none(self):
        service = FrameService()
        self.assertIsNone(service.from_credential(None))
        self.assertIsNone(service.from_credential(""))
        self.assertIsNone(service.from_credential("not-a-credential"))
        self.assertIsNone(service.from_credential("x" * 500))

    def test_removed_frame_is_not_found(self):
        service = FrameService()
        frame, credential = service.register(PHONE_UA, "10.0.0.5")
        Frame.objects.filter(pk=frame.pk).update(deleted=True)
        self.assertIsNone(service.from_credential(credential))


class TestRecordRequest(TestCase):
    def setUp(self):
        self.service = FrameService()

    def register(self, user_agent=IPAD_UA, keep_awake=True):
        frame, _ = self.service.register(user_agent, "10.0.0.5")
        Frame.objects.filter(pk=frame.pk).update(keep_awake=keep_awake)
        frame.refresh_from_db()
        return frame

    def test_polling_every_second_for_two_minutes_writes_last_seen_twice(self):
        frame = self.register()
        start = timezone.now()
        with CaptureQueriesContext(connection) as queries:
            for second in range(1, 121):
                with at(start + timedelta(seconds=second)):
                    self.service.record_request(frame, "10.0.0.5", IPAD_UA, PLAYING)
        self.assertLessEqual(len(status_writes(queries.captured_queries)), 2)
        self.assertGreaterEqual(len(status_writes(queries.captured_queries)), 1)

    def test_unchanged_status_is_written_once(self):
        frame = self.register()
        with CaptureQueriesContext(connection) as queries:
            for _ in range(5):
                self.service.record_request(frame, "10.0.0.5", IPAD_UA, PLAYING)
        self.assertEqual(len(status_writes(queries.captured_queries, "lock")), 1)

    def test_snapshot_is_cached_only_when_something_changed(self):
        frame = self.register()
        self.service.record_request(frame, "10.0.0.5", IPAD_UA, PLAYING)
        with mock.patch("smplfrm.services.frame_service.cache.set") as cache_set:
            for _ in range(5):
                self.service.record_request(frame, "10.0.0.5", IPAD_UA, PLAYING)
            cache_set.assert_not_called()
            self.service.record_request(
                frame, "10.0.0.5", IPAD_UA, "fullscreen=0;visibility=hidden"
            )
            cache_set.assert_called_once()

    def test_two_frames_behind_one_ip_and_user_agent_keep_their_own_status(self):
        kitchen = self.register()
        hall = self.register()
        self.service.record_request(
            kitchen, "10.0.0.5", IPAD_UA, "fullscreen=1;visibility=visible"
        )
        self.service.record_request(
            hall, "10.0.0.5", IPAD_UA, "fullscreen=0;visibility=hidden"
        )
        kitchen_status = FrameStatus.objects.get(frame=kitchen)
        hall_status = FrameStatus.objects.get(frame=hall)
        self.assertEqual(
            (kitchen_status.fullscreen, kitchen_status.visibility), ("1", "visible")
        )
        self.assertEqual(
            (hall_status.fullscreen, hall_status.visibility), ("0", "hidden")
        )

    def test_only_the_latest_of_three_statuses_is_kept(self):
        frame = self.register(keep_awake=True)
        for header in (
            "lock=held;fullscreen=1;standalone=browser;visibility=visible",
            "lock=none;video=paused;fullscreen=0;visibility=hidden",
            PLAYING,
        ):
            self.service.record_request(frame, "10.0.0.5", IPAD_UA, header)
        status = FrameStatus.objects.get(frame=frame)
        self.assertEqual(status.fullscreen, "1")
        self.assertEqual(status.display_mode, "browser")
        self.assertEqual(status.visibility, "visible")
        self.assertEqual(status.lock, "none")
        self.assertEqual(status.video, "playing")
        self.assertEqual(status.video_time, "advancing")
        self.assertEqual(status.video_loop, "manual")
        self.assertEqual(status.video_pip, "0")
        self.assertIsNotNone(status.reported_at)
        self.assertEqual(FrameStatus.objects.filter(frame=frame).count(), 1)

    def test_a_field_missing_from_the_latest_status_is_cleared(self):
        frame = self.register(keep_awake=True)
        self.service.record_request(
            frame, "10.0.0.5", IPAD_UA, "lock=held;fullscreen=1"
        )
        self.service.record_request(frame, "10.0.0.5", IPAD_UA, "fullscreen=0")
        status = FrameStatus.objects.get(frame=frame)
        self.assertIsNone(status.lock)
        self.assertEqual(status.fullscreen, "0")

    def test_no_status_history_table_exists(self):
        tables = connection.introspection.table_names()
        self.assertEqual(
            [t for t in tables if t.startswith("frame_status")], ["frame_status"]
        )

    def test_keep_awake_fields_are_dropped_when_keep_awake_is_off(self):
        frame = self.register(keep_awake=False)
        self.service.record_request(frame, "10.0.0.5", IPAD_UA, PLAYING)
        status = FrameStatus.objects.get(frame=frame)
        self.assertEqual(
            (status.fullscreen, status.display_mode, status.visibility),
            ("1", "browser", "visible"),
        )
        for column in (
            "wake_lock_api",
            "lock",
            "video",
            "video_time",
            "video_muted",
            "video_loop",
            "video_visible",
            "video_pip",
        ):
            self.assertIsNone(getattr(status, column), column)

    def test_invalid_header_stores_nothing(self):
        frame = self.register()
        self.service.record_request(frame, "10.0.0.5", IPAD_UA, "evil=<script>")
        self.assertIsNone(FrameStatus.objects.get(frame=frame).reported_at)

    def test_cache_failure_does_not_raise(self):
        frame = self.register()
        with mock.patch(
            "smplfrm.services.frame_service.cache.get", side_effect=ConnectionError
        ):
            self.service.record_request(frame, "10.0.0.5", IPAD_UA, PLAYING)


class TestHealth(TestCase):
    def setUp(self):
        frame, _ = FrameService().register(IPAD_UA, "10.0.0.5")
        self.status = FrameStatus.objects.get(frame=frame)
        self.now = timezone.now()

    def health(self, seen_seconds_ago, refresh_interval_ms, visibility="visible"):
        self.status.last_seen = self.now - timedelta(seconds=seen_seconds_ago)
        self.status.visibility = visibility
        return FrameService.health(self.status, refresh_interval_ms, now=self.now)

    def test_stale_line_has_a_120_second_floor(self):
        self.assertEqual(self.health(119, 30000), "ok")
        self.assertEqual(self.health(121, 30000), "stale")

    def test_stale_line_is_three_refreshes_when_longer(self):
        self.assertEqual(self.health(179, 60000), "ok")
        self.assertEqual(self.health(181, 60000), "stale")

    def test_recent_frame_with_a_hidden_page_is_asleep(self):
        self.assertEqual(self.health(10, 30000, visibility="hidden"), "asleep")

    def test_stale_wins_over_asleep(self):
        self.assertEqual(self.health(500, 30000, visibility="hidden"), "stale")

    def test_never_seen_is_stale(self):
        self.status.last_seen = None
        self.assertEqual(FrameService.health(self.status, 30000), "stale")


class TestHealthIsNotStored(TestCase):
    def test_frame_tables_have_no_stale_or_asleep_column(self):
        columns = {f.column for f in Frame._meta.concrete_fields} | {
            f.column for f in FrameStatus._meta.concrete_fields
        }
        for word in ("stale", "asleep", "health"):
            self.assertFalse([c for c in columns if word in c], word)


class TestFlagDefaultsCopy(TestCase):
    """The settings window's copy of the flag defaults matches the server's."""

    def test_main_js_copy_matches_the_server_table(self):
        source = MAIN_JS.read_text()
        block = re.search(
            r"FRAME_FLAG_DEFAULTS = \{(.*?)\n\};", source, flags=re.DOTALL
        )
        self.assertIsNotNone(block, "FRAME_FLAG_DEFAULTS not found in main.js")
        # Lines such as: tv: { keepAwake: true, touchEnabled: false },
        copy = {
            device_type: (keep_awake == "true", touch_enabled == "true")
            for device_type, keep_awake, touch_enabled in re.findall(
                r"(\w+):\s*\{\s*keepAwake:\s*(true|false),"
                r"\s*touchEnabled:\s*(true|false)\s*\}",
                block.group(1),
            )
        }
        self.assertEqual(copy, dict(FLAG_DEFAULTS))


class TestApprove(TestCase):
    """The one step that turns a pending frame into an active one."""

    def test_a_pending_frame_gets_one_active_row_with_the_time_of_approval(self):
        frame, _ = FrameService().register("Browser", "10.0.0.1")
        before = timezone.now()

        changed = FrameService().approve(frame)

        self.assertTrue(changed)
        states = list(FrameState.objects.filter(frame=frame).order_by("created", "pk"))
        self.assertEqual([s.state for s in states], ["pending", "active"])
        self.assertIsNone(states[0].approved_at)
        self.assertGreaterEqual(states[1].approved_at, before)

    def test_a_frame_that_is_not_pending_is_left_alone(self):
        for state in (FrameState.STATE_ACTIVE, FrameState.STATE_BLOCKED):
            frame, _ = FrameService().register("Browser", "10.0.0.1")
            FrameState.objects.create(frame=frame, state=state)

            self.assertFalse(FrameService().approve(frame))
            self.assertEqual(FrameState.objects.filter(frame=frame).count(), 2)

    def test_the_state_comes_from_the_database_and_not_from_the_frame_object(self):
        frame, credential = FrameService().register("Browser", "10.0.0.1")
        cached = FrameService().from_credential(credential)
        FrameState.objects.create(frame=frame, state=FrameState.STATE_BLOCKED)

        # The cached copy still says pending; the database says blocked.
        self.assertFalse(FrameService().approve(cached))

    def test_the_cached_copy_is_dropped_so_the_next_read_sees_active(self):
        frame, credential = FrameService().register("Browser", "10.0.0.1")
        FrameService().from_credential(credential)  # cache it as pending

        with self.captureOnCommitCallbacks(execute=True):
            FrameService().approve(frame)

        fresh = FrameService().from_credential(credential)
        self.assertEqual(fresh.current_state.state, FrameState.STATE_ACTIVE)

    def test_a_pending_copy_in_the_cache_stays_until_the_row_is_stored(self):
        frame, credential = FrameService().register("Browser", "10.0.0.1")
        FrameService().from_credential(credential)

        # Inside a step that has not committed, the cache is not dropped yet,
        # so a request cannot cache a copy of the old state in between.
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            FrameService().approve(frame)

        self.assertEqual(len(callbacks), 1)
