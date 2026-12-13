"""Static pieces that let a tablet run the frame like a kiosk.

The web manifest opens a home-screen install without browser bars, the
keep-awake fallback video ships with the app rather than from a CDN, and the
wiki links the page that explains both.
"""

import json
import re
from pathlib import Path

from django.test import SimpleTestCase

APP_DIR = Path(__file__).resolve().parent.parent.parent
STATIC_DIR = APP_DIR / "static"
DOCS_DIR = APP_DIR.parents[2] / "docs"
KEEP_AWAKE_VIDEO = STATIC_DIR / "assets" / "keep-awake.mp4"

# A couple of seconds of black frames encode to under 2 KB; 16 KB leaves room
# for a re-encode while still catching a real video committed by mistake.
MAX_VIDEO_BYTES = 16 * 1024


class TestWebManifest(SimpleTestCase):
    def test_home_screen_install_opens_fullscreen(self):
        manifest = json.loads((STATIC_DIR / "site.webmanifest").read_text())
        self.assertEqual(manifest.get("display"), "fullscreen")


class TestKeepAwakeVideo(SimpleTestCase):
    def test_video_is_self_hosted_and_tiny(self):
        self.assertTrue(KEEP_AWAKE_VIDEO.is_file())
        self.assertLessEqual(KEEP_AWAKE_VIDEO.stat().st_size, MAX_VIDEO_BYTES)

    def test_video_is_an_mp4(self):
        # ISO base media files start with a box whose type is "ftyp".
        self.assertEqual(KEEP_AWAKE_VIDEO.read_bytes()[4:8], b"ftyp")

    def test_video_has_one_video_and_one_audio_track(self):
        # Each track has a handler box: "hdlr", 4 bytes of version and flags,
        # 4 bytes pre_defined, then the handler type. Safari on an iPad over
        # plain http still slept with a video-only file; WebKit seems to
        # hold the screen on only for a video that has an audio track.
        handlers = re.findall(
            rb"hdlr.{8}(vide|soun)", KEEP_AWAKE_VIDEO.read_bytes(), re.DOTALL
        )
        self.assertEqual(sorted(handlers), [b"soun", b"vide"])


class TestKioskDocs(SimpleTestCase):
    def test_home_page_links_kiosk_page(self):
        self.assertTrue((DOCS_DIR / "Kiosk-and-tablets.md").is_file())
        self.assertIn("(Kiosk-and-tablets)", (DOCS_DIR / "Home.md").read_text())
