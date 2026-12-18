"""Spotify is on or off by the config of the frame that asks.

A frame in a group shows its group's config, so Spotify is on for it when
that config turns Spotify on, even while the active config does not. An
ungrouped frame, and a caller with no frame, follow the active config. The
client id and secret are one row for the whole install either way.
"""

from unittest.mock import patch

from django.test import Client, TestCase

from smplfrm.models import Config, FrameGroup, Plugin
from smplfrm.plugins.spotify import SpotifyPlugin
from smplfrm.services.frame_service import COOKIE_NAME, FrameService

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0 Safari/537.36"


@patch("smplfrm.plugins.spotify.spotify.SpotifyOAuth")
class TestSpotifyFollowsTheFramesConfig(TestCase):
    def setUp(self):
        Config.objects.all().delete()
        self.active = Config.objects.create(
            name="custom-active", is_active=True, plugins=[]
        )
        self.music = Config.objects.create(name="custom-music", plugins=["spotify"])
        plugin = Plugin.objects.get(name="spotify")
        plugin.settings = {"client_id": "id", "client_secret": "secret"}
        plugin.save()

        self.grouped, self.grouped_credential = FrameService().register(UA, "10.0.0.5")
        self.grouped.group = FrameGroup.objects.create(name="Den", config=self.music)
        self.grouped.save()
        self.ungrouped, self.ungrouped_credential = FrameService().register(
            UA, "10.0.0.6"
        )

    def test_on_for_a_frame_whose_group_config_turns_it_on(self, _oauth):
        self.assertTrue(SpotifyPlugin(frame=self.grouped).is_ready)

    def test_off_for_an_ungrouped_frame_when_the_active_config_has_it_off(self, _oauth):
        self.assertFalse(SpotifyPlugin(frame=self.ungrouped).is_ready)

    def test_off_for_a_caller_with_no_frame_when_the_active_config_has_it_off(
        self, _oauth
    ):
        self.assertFalse(SpotifyPlugin().is_ready)

    def test_status_route_answers_for_the_frame_that_asks(self, _oauth):
        for credential, configured in (
            (self.grouped_credential, True),
            (self.ungrouped_credential, False),
        ):
            with self.subTest(configured=configured):
                client = Client()
                client.cookies[COOKIE_NAME] = credential
                with patch(
                    "smplfrm.plugins.spotify.spotify.SpotifyPlugin.get_now_playing",
                    return_value={"success": True, "is_playing": False, "track": None},
                ):
                    response = client.get("/api/v1/plugins/spotify/status")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.json()["data"]["attributes"]["configured"], configured
                )
