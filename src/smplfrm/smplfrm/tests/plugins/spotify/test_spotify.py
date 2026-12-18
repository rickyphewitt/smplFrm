from django.test import TestCase
from unittest.mock import patch, Mock

from smplfrm.models import Plugin
from smplfrm.plugins.spotify import SpotifyPlugin


class TestSpotifyService(TestCase):
    @patch("smplfrm.plugins.spotify.spotify.SpotifyOAuth")
    def setUp(self, mock_spotify_oauth):
        from smplfrm.services.config_service import ConfigService

        config = ConfigService().load_config()
        config.plugins = ["spotify"]
        config.save()

        plugin = Plugin.objects.get(name="spotify")
        plugin.settings = {"client_id": "foo", "client_secret": "bar"}
        plugin.save()

        mock_spotify_oauth.return_value = Mock()
        self.service = SpotifyPlugin()
        self.service.configure()
        self.service.cache_manager = Mock()
        self.service.cache_manager.get_cached_token.return_value = {
            "access_token": "test-token",
            "refresh_token": "test-refresh-token",
        }
        self.spotify_now_playing = {
            "currently_playing_type": "track",
            "is_playing": True,
            "item": {
                "uri": "spotify:track:abc123",
                "artists": [{"name": "artist1"}, {"name": "artist2"}],
                "name": "songName",
            },
        }

    def test_spotify_missing_config(self):
        plugin = Plugin.objects.get(name="spotify")
        incomplete_settings = (
            {"client_id": "", "client_secret": "secret"},
            {"client_id": "client-id", "client_secret": ""},
        )

        # OAuth cannot operate with only half of the client credential pair.
        for settings in incomplete_settings:
            with self.subTest(settings=settings):
                plugin.settings = settings
                plugin.save()
                self.assertFalse(SpotifyPlugin().is_ready)

    @patch("smplfrm.plugins.spotify.spotify.Spotify")
    def test_spotify_returns_success(self, mock_spotify):
        mock_spotify_instance = Mock()
        mock_spotify.return_value = mock_spotify_instance
        mock_spotify_instance.current_user_playing_track.return_value = (
            self.spotify_now_playing
        )

        ret_value = self.service.get_now_playing()
        self.assertTrue(ret_value["success"])
        self.assertTrue(ret_value["is_playing"])
        self.assertEqual(ret_value["track"]["artist"], "artist1")
        self.assertEqual(ret_value["track"]["song"], "songName")

    @patch("smplfrm.plugins.spotify.spotify.Spotify")
    def test_spotify_returns_success_unsupported_type(self, mock_spotify):
        mock_spotify_instance = Mock()
        mock_spotify.return_value = mock_spotify_instance
        mock_spotify_instance.current_user_playing_track.return_value = {
            "currently_playing_type": "not_supported",
            "is_playing": True,
            "item": {"uri": None, "name": "Unknown"},
        }

        ret_value = self.service.get_now_playing()
        self.assertTrue(ret_value["success"])
        self.assertEqual(ret_value["track"]["artist"], "Unsupported Type")
        self.assertEqual(ret_value["track"]["song"], "not_supported")

    @patch("smplfrm.plugins.spotify.spotify.Spotify")
    def test_spotify_returns_success_episode_with_no_item(self, mock_spotify):
        """Test that episodes return static labels when item is None."""
        mock_spotify_instance = Mock()
        mock_spotify.return_value = mock_spotify_instance
        mock_spotify_instance.current_user_playing_track.return_value = {
            "currently_playing_type": "episode",
            "is_playing": True,
            "item": None,
        }

        ret_value = self.service.get_now_playing()
        self.assertTrue(ret_value["success"])
        self.assertTrue(ret_value["is_playing"])
        self.assertEqual(ret_value["track"]["artist"], "Awesome")
        self.assertEqual(ret_value["track"]["song"], "Podcast")
        self.assertIsNone(ret_value["track"]["uri"])

    @patch("smplfrm.plugins.spotify.spotify.Spotify")
    def test_spotify_returns_exception(self, mock_spotify):
        mock_spotify.side_effect = Exception
        ret_value = self.service.get_now_playing()
        self.assertFalse(ret_value["success"])

    def test_spotify_callback(self):
        ret_value = self.service.callback("foo")
        self.assertTrue(ret_value["success"])

    @patch("smplfrm.plugins.spotify.spotify.SpotifyOAuth")
    def test_ready_whatever_the_configs_turn_on(self, _oauth):
        # The plugin knows nothing of configs: with its settings in place it
        # is ready even when no config turns it on. The routes decide per
        # frame whether to use it.
        from smplfrm.models import Config

        Config.objects.update(plugins=[])

        self.assertTrue(SpotifyPlugin().is_ready)

    @patch.dict(
        "os.environ",
        {
            "SMPL_FRM_PLUGINS_SPOTIFY_CLIENT_ID": "env_id",
            "SMPL_FRM_PLUGINS_SPOTIFY_CLIENT_SECRET": "env_secret",
        },
    )
    def test_env_overrides_db_settings(self):
        """Test that env vars override DB plugin settings on sync."""
        from smplfrm.services.plugin_service import PluginService

        plugin = Plugin.objects.get(name="spotify")
        plugin.settings = {"client_id": "db_id", "client_secret": "db_secret"}
        plugin.save()

        PluginService().sync_plugins()

        plugin.refresh_from_db()
        self.assertEqual(plugin.settings["client_id"], "env_id")
        self.assertEqual(plugin.settings["client_secret"], "env_secret")

    @patch.dict(
        "os.environ",
        {
            "SMPL_FRM_PLUGINS_SPOTIFY_CLIENT_ID": "",
            "SMPL_FRM_PLUGINS_SPOTIFY_CLIENT_SECRET": "",
        },
    )
    def test_db_settings_preserved_when_no_env_vars(self):
        """Test that DB settings are preserved when no env vars are set."""
        from smplfrm.services.plugin_service import PluginService

        plugin = Plugin.objects.get(name="spotify")
        plugin.settings = {"client_id": "db_id", "client_secret": "db_secret"}
        plugin.save()

        PluginService().sync_plugins()

        plugin.refresh_from_db()
        self.assertEqual(plugin.settings["client_id"], "db_id")
        self.assertEqual(plugin.settings["client_secret"], "db_secret")

    @patch.dict(
        "os.environ",
        {
            "SMPL_FRM_PLUGINS_SPOTIFY_CLIENT_ID": "env_id",
            "SMPL_FRM_PLUGINS_SPOTIFY_CLIENT_SECRET": "",
        },
    )
    def test_env_overrides_merge_with_db(self):
        """Test that env vars merge with existing DB settings."""
        from smplfrm.services.plugin_service import PluginService

        plugin = Plugin.objects.get(name="spotify")
        plugin.settings = {"client_id": "db_id", "client_secret": "db_secret"}
        plugin.save()

        PluginService().sync_plugins()

        plugin.refresh_from_db()
        self.assertEqual(plugin.settings["client_id"], "env_id")
        self.assertEqual(plugin.settings["client_secret"], "db_secret")

    @patch.dict(
        "os.environ",
        {
            "SMPL_FRM_PLUGINS_SPOTIFY_CLIENT_ID": "",
        },
    )
    def test_empty_env_var_skipped(self):
        """Test that empty env vars are skipped and DB value preserved."""
        from smplfrm.services.plugin_service import PluginService

        plugin = Plugin.objects.get(name="spotify")
        plugin.settings = {"client_id": "db_id", "client_secret": "db_secret"}
        plugin.save()

        PluginService().sync_plugins()

        plugin.refresh_from_db()
        self.assertEqual(plugin.settings["client_id"], "db_id")

    @patch.dict(
        "os.environ",
        {
            "SMPL_FRM_PLUGINS_SPOTIFY_CLIENT_ID": "",
        },
    )
    def test_empty_env_var_logs_warning(self):
        """Test that empty env var logs a warning."""
        svc = SpotifyPlugin()
        with self.assertLogs("smplfrm.plugins.base", level="WARNING") as cm:
            svc.get_env_overrides()
        self.assertTrue(
            any("SMPL_FRM_PLUGINS_SPOTIFY_CLIENT_ID" in msg for msg in cm.output)
        )
