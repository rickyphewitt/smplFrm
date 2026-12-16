"""A frame's User-Agent maps to one of five device types."""

from django.test import SimpleTestCase

from smplfrm.services.frame_device_type import (
    browser_name,
    device_type_from_user_agent,
)

IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
)
ANDROID_PHONE = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
)
ANDROID_TABLET = (
    "Mozilla/5.0 (Linux; Android 13; SM-X700) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
WINDOWS_CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
# iPad Safari in its default desktop mode sends a Mac User-Agent.
IPAD_DESKTOP_MODE = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/26.0 Safari/605.1.15"
)
FIRE_TV = (
    "Mozilla/5.0 (Linux; Android 9; AFTMM Build/PS7633) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Silk/131.3.1 like Chrome/131.0.6778.260 Safari/537.36"
)
SAMSUNG_TIZEN = (
    "Mozilla/5.0 (SMART-TV; LINUX; Tizen 6.0) AppleWebKit/537.36 "
    "(KHTML, like Gecko) 76.0.3809.146/6.0 TV Safari/537.36"
)


class TestDeviceTypeFromUserAgent(SimpleTestCase):
    def test_fixture_user_agents_map_to_their_device_type(self):
        cases = [
            ("iPhone", IPHONE, "phone"),
            ("Android phone", ANDROID_PHONE, "phone"),
            ("Android tablet", ANDROID_TABLET, "tablet"),
            ("Windows Chrome", WINDOWS_CHROME, "desktop"),
            ("iPad in desktop mode", IPAD_DESKTOP_MODE, "desktop"),
            ("Fire TV", FIRE_TV, "tv"),
            ("Samsung Tizen TV", SAMSUNG_TIZEN, "tv"),
            ("empty", "", "unknown"),
        ]
        for label, user_agent, expected in cases:
            with self.subTest(label):
                self.assertEqual(device_type_from_user_agent(user_agent), expected)

    def test_unrecognised_user_agent_is_unknown(self):
        self.assertEqual(device_type_from_user_agent("curl/8.0"), "unknown")


class TestBrowserName(SimpleTestCase):
    def test_names_the_browser_family(self):
        self.assertEqual(browser_name(IPAD_DESKTOP_MODE), "Safari")
        self.assertEqual(browser_name(WINDOWS_CHROME), "Chrome")

    def test_falls_back_when_unknown(self):
        self.assertEqual(browser_name(""), "Browser")
        self.assertEqual(browser_name("x"), "Browser")
