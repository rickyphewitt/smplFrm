"""The frame page registers a new frame; nothing else does.

A browser without a valid frame cookie that loads ``/`` becomes a pending
frame and gets an HttpOnly cookie holding its credential. The database
keeps only the credential's hash, and neither the page nor the logs show
the credential or the hash.
"""

import logging
from unittest import mock

from django.conf import settings
from django.test import Client, TestCase, override_settings

from smplfrm.models import Config, Frame, FrameState, FrameStatus
from smplfrm.services.frame_service import COOKIE_NAME, hash_credential

IPAD_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/26.0 Safari/605.1.15"
)
PLAYING = (
    "secure_context=0;wake_lock_api=0;lock=none;video=playing;"
    "video_time=advancing;video_muted=0;video_loop=manual;video_visible=1;"
    "video_pip=0;fullscreen=1;standalone=browser;visibility=visible;gesture_age=4"
)


def anon_rate(rate):
    rest = dict(settings.REST_FRAMEWORK)
    rest["DEFAULT_THROTTLE_RATES"] = {
        **settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"],
        "global_anon": rate,
    }
    return override_settings(REST_FRAMEWORK=rest)


class _CaptureAll(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(self.format(record))


class FramePageTestBase(TestCase):
    def setUp(self):
        Config.objects.get_or_create(is_active=True, defaults={"name": "test"})

    def load(self, client=None, **headers):
        client = client or Client()
        return client.get("/", headers={"User-Agent": IPAD_UA, **headers})


class TestRegistration(FramePageTestBase):
    def test_first_load_creates_one_pending_frame_with_an_httponly_cookie(self):
        response = self.load()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Frame.objects.count(), 1)
        frame = Frame.objects.get()
        self.assertEqual(frame.current_state.state, FrameState.STATE_PENDING)
        self.assertEqual(frame.states.count(), 1)
        self.assertEqual(frame.device_type, Frame.DEVICE_DESKTOP)

        cookie = response.cookies[COOKIE_NAME]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertEqual(cookie["path"], "/")
        self.assertGreater(int(cookie["max-age"]), 9 * 365 * 24 * 60 * 60)
        self.assertEqual(frame.credential_hash, hash_credential(cookie.value))
        self.assertNotEqual(frame.credential_hash, cookie.value)

    def test_page_names_the_frame_and_its_keep_awake_flag(self):
        response = self.load()
        frame = Frame.objects.get()
        html = response.content.decode()
        self.assertIn(f'data-frame-id="{frame.external_id}"', html)
        # The iPad reads as a desktop, and still keeps its screen awake.
        self.assertEqual(frame.device_type, Frame.DEVICE_DESKTOP)
        self.assertIn('data-keep-awake="true"', html)

    def test_load_with_the_cookie_registers_nothing_new(self):
        client = Client()
        self.load(client)
        response = self.load(client)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Frame.objects.count(), 1)
        self.assertNotIn(COOKIE_NAME, response.cookies)

    def test_unknown_cookie_is_treated_as_no_cookie(self):
        client = Client()
        client.cookies[COOKIE_NAME] = "made-up"
        self.load(client)
        self.assertEqual(Frame.objects.count(), 1)

    def test_api_requests_without_a_cookie_create_no_frame(self):
        for path in (
            "/api/v1/images",
            "/api/v1/images_metadata",
            "/api/v1/configs",
            "/api/v1/frames",
        ):
            with self.subTest(path):
                Client().get(path, headers={"User-Agent": IPAD_UA})
        self.assertEqual(Frame.objects.count(), 0)

    def test_status_header_from_the_frame_is_stored_on_its_status(self):
        client = Client()
        self.load(client)
        client.get(
            "/api/v1/images",
            headers={"User-Agent": IPAD_UA, "X-Smplfrm-Display": PLAYING},
        )
        status = FrameStatus.objects.get()
        self.assertEqual(status.fullscreen, "1")
        self.assertEqual(status.visibility, "visible")


class TestCookieSecureFlag(FramePageTestBase):
    @override_settings(SMPL_FRM_PROTOCOL="http://")
    def test_plain_http_install_sets_no_secure_flag(self):
        cookie = self.load().cookies[COOKIE_NAME]
        self.assertFalse(cookie["secure"])

    @override_settings(SMPL_FRM_PROTOCOL="https://")
    def test_https_install_sets_secure_even_when_the_proxy_speaks_http(self):
        # The test client talks plain http, as the app does behind a TLS proxy.
        cookie = self.load().cookies[COOKIE_NAME]
        self.assertTrue(cookie["secure"])


class TestRegistrationFailure(FramePageTestBase):
    def test_failed_registration_still_renders_the_page_with_no_frame(self):
        with (
            mock.patch(
                "smplfrm.views.index_view.FrameService.register",
                side_effect=RuntimeError("database is locked"),
            ),
            self.assertLogs("smplfrm.views.index_view", level="ERROR") as logs,
        ):
            response = self.load()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(COOKIE_NAME, response.cookies)
        self.assertIn('data-frame-id=""', response.content.decode())
        # A page with no frame still keeps the screen awake.
        self.assertIn('data-keep-awake="true"', response.content.decode())
        self.assertEqual(Frame.objects.count(), 0)
        self.assertEqual(len(logs.records), 1)
        self.assertIsNotNone(logs.records[0].exc_info)

    def test_failed_throttle_check_still_renders_the_page_with_no_frame(self):
        with (
            mock.patch(
                "smplfrm.views.index_view.GlobalAnonThrottle.allow_request",
                side_effect=RuntimeError("cache down"),
            ),
            self.assertLogs("smplfrm.views.index_view", level="ERROR"),
        ):
            response = self.load()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(COOKIE_NAME, response.cookies)
        self.assertIn('data-keep-awake="true"', response.content.decode())
        self.assertEqual(Frame.objects.count(), 0)


class TestHeadRegistersNothing(FramePageTestBase):
    def test_head_request_creates_no_frame_and_sets_no_cookie(self):
        response = Client().head("/", headers={"User-Agent": IPAD_UA})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(COOKIE_NAME, response.cookies)
        self.assertEqual(Frame.objects.count(), 0)


class TestRegistrationThrottle(FramePageTestBase):
    @anon_rate("3/minute")
    def test_fourth_cookieless_load_renders_but_registers_nothing(self):
        known = Client()
        self.load(known)
        self.load()
        self.load()
        self.assertEqual(Frame.objects.count(), 3)

        response = self.load()
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(COOKIE_NAME, response.cookies)
        self.assertIn('data-frame-id=""', response.content.decode())
        # A page with no frame still keeps the screen awake.
        self.assertIn('data-keep-awake="true"', response.content.decode())
        self.assertEqual(Frame.objects.count(), 3)

        response = self.load(known)
        self.assertEqual(response.status_code, 200)
        frame = Frame.objects.order_by("pk").first()
        self.assertIn(f'data-frame-id="{frame.external_id}"', response.content.decode())


class TestNoSecretsShown(FramePageTestBase):
    def test_page_and_logs_never_show_the_credential_or_its_hash(self):
        handler = _CaptureAll()
        root = logging.getLogger()
        old_level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        try:
            client = Client()
            first = self.load(client)
            credential = first.cookies[COOKIE_NAME].value
            digest = hash_credential(credential)
            pages = [first.content.decode(), self.load(client).content.decode()]
            for path in ("/api/v1/images", "/api/v1/frames", "/api/v1/frame_statuses"):
                response = client.get(
                    path,
                    headers={"User-Agent": IPAD_UA, "X-Smplfrm-Display": PLAYING},
                )
                pages.append(response.content.decode())
        finally:
            root.removeHandler(handler)
            root.setLevel(old_level)
        for text in pages + handler.lines:
            self.assertNotIn(credential, text)
            self.assertNotIn(digest, text)


class TestProbesAreLeftAlone(TestCase):
    def test_health_with_a_cookie_touches_no_database(self):
        client = Client()
        client.cookies[COOKIE_NAME] = "anything"
        with self.assertNumQueries(0):
            response = client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Frame.objects.count(), 0)
