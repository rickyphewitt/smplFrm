from django.test import TestCase

from smplfrm.models import Config
from smplfrm.services.frame_service import FrameService
from smplfrm.services.frame_settings_resolver import FrameSettingsResolver

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15"


class TestFrameSettingsResolver(TestCase):
    def test_a_frame_and_no_frame_both_get_the_active_config(self):
        Config.objects.all().delete()
        active = Config.objects.create(name="smplFrm Default", is_active=True)
        Config.objects.create(name="custom-1")
        frame, _ = FrameService().register(IPHONE, "10.0.0.2")
        resolver = FrameSettingsResolver()

        self.assertEqual(resolver.for_frame(None), active)
        # One resolver reads the config once.
        with self.assertNumQueries(0):
            self.assertEqual(resolver.for_frame(frame), active)
