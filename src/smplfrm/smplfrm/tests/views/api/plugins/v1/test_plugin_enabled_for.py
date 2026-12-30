"""A plugin is on or off by the config of the frame that asks.

A frame in a group shows its group's config, so a plugin is on for it when
that config turns the plugin on, even while the active config does not. An
ungrouped frame, and a request with no frame cookie, follow the active
config. Plugins themselves take no frame or config; the routes ask.
"""

import inspect
from unittest.mock import patch

from django.test import Client, RequestFactory, TestCase

from smplfrm.models import Config, FrameGroup
from smplfrm.plugins import PLUGIN_REGISTRY
from smplfrm.plugins.base import BasePlugin
from smplfrm.services.frame_service import COOKIE_NAME, FrameService
from smplfrm.views.api.plugins.v1.enabled import plugin_enabled_for

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0 Safari/537.36"
VIEW = "smplfrm.views.api.plugins.v1.spotify.spotify_view.SpotifyPlugin"


class TestPluginEnabledFor(TestCase):
    def setUp(self):
        Config.objects.all().delete()
        self.active = Config.objects.create(
            name="custom-active", is_active=True, plugins=[]
        )
        self.music = Config.objects.create(name="custom-music", plugins=["spotify"])
        self.grouped, self.grouped_credential = FrameService().register(UA, "10.0.0.5")
        self.grouped.group = FrameGroup.objects.create(name="Den", config=self.music)
        self.grouped.save()
        self.ungrouped, self.ungrouped_credential = FrameService().register(
            UA, "10.0.0.6"
        )

    def request_for(self, frame):
        request = RequestFactory().get("/")
        request.frame = frame
        return request

    def client_for(self, credential):
        client = Client()
        client.cookies[COOKIE_NAME] = credential
        return client

    def test_on_for_a_frame_whose_group_config_turns_it_on(self):
        self.assertTrue(plugin_enabled_for(self.request_for(self.grouped), "spotify"))

    def test_off_for_an_ungrouped_frame_when_the_active_config_has_it_off(self):
        self.assertFalse(
            plugin_enabled_for(self.request_for(self.ungrouped), "spotify")
        )

    def test_a_request_with_no_frame_follows_the_active_config(self):
        self.assertFalse(plugin_enabled_for(self.request_for(None), "spotify"))
        self.active.plugins = ["spotify"]
        self.active.save()
        self.assertTrue(plugin_enabled_for(self.request_for(None), "spotify"))

    def test_status_answers_not_configured_for_a_frame_that_has_it_off(self):
        for credential, configured in (
            (self.grouped_credential, True),
            (self.ungrouped_credential, False),
        ):
            with self.subTest(configured=configured), patch(VIEW) as plugin:
                plugin.return_value.is_ready = True
                plugin.return_value.get_now_playing.return_value = {
                    "success": True,
                    "is_playing": False,
                    "track": None,
                }
                response = self.client_for(credential).get(
                    "/api/v1/plugins/spotify/status"
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.json()["data"]["attributes"]["configured"], configured
                )

    def test_auth_answers_412_for_a_frame_that_has_it_off(self):
        with patch(VIEW) as plugin:
            # A plain answer, so a missing check fails here instead of
            # storing a mock in the session.
            plugin.return_value.auth.return_value = {
                "success": True,
                "state": "s" * 43,
                "auth_url": "https://accounts.spotify.com/authorize",
            }
            response = self.client_for(self.ungrouped_credential).get(
                "/api/v1/plugins/spotify/auth"
            )
        self.assertEqual(response.status_code, 412)
        self.assertEqual(response.json()["errors"][0]["code"], "spotify_not_configured")
        plugin.return_value.auth.assert_not_called()

    def test_callback_answers_412_for_a_frame_that_has_it_off(self):
        client = self.client_for(self.ungrouped_credential)
        session = client.session
        session["spotify_oauth_state"] = "a-state"
        session.save()
        with patch(VIEW) as plugin:
            plugin.return_value.callback.return_value = {"success": True}
            response = client.get(
                "/api/v1/plugins/spotify/callback?state=a-state&code=c"
            )
        self.assertEqual(response.status_code, 412)
        plugin.return_value.callback.assert_not_called()


class TestPluginsTakeNoFrame(TestCase):
    def test_plugins_have_no_install_wide_switch(self):
        for cls in (BasePlugin, *PLUGIN_REGISTRY):
            with self.subTest(plugin=cls.__name__):
                self.assertFalse(hasattr(cls, "is_enabled"))

    def test_every_plugin_is_built_with_no_frame_or_config(self):
        self.assertNotIn("frame", inspect.signature(BasePlugin.__init__).parameters)
        for cls in PLUGIN_REGISTRY:
            with self.subTest(plugin=cls.__name__):
                params = inspect.signature(cls.__init__).parameters
                self.assertEqual(list(params), ["self"])
                self.assertIsInstance(cls(), BasePlugin)
