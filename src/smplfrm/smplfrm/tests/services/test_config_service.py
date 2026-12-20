from django.test import TestCase
from unittest.mock import patch

from smplfrm.models import Config
from smplfrm.services.config_service import (
    CONFIG_LIMIT,
    ConfigService,
    is_preset_name,
)
from smplfrm.themes import DEFAULT_THEME_ID
from smplfrm.tests.themes.fixture_theme import (
    ContractFixtureTheme,
    registry_with_fixture,
)

FIXTURE_THEME_ID = ContractFixtureTheme().id


class TestConfigService(TestCase):
    """Test suite for ConfigService."""

    def setUp(self):
        """Set up test fixtures."""
        Config.objects.all().delete()
        self.config = Config.objects.create(
            name="smplFrm",
            is_active=True,
            display_date=True,
            display_clock=True,
            image_refresh_interval=30000,
        )

    def test_get_active_returns_active_config(self):
        """Test get_active returns the active config."""
        service = ConfigService()
        active, created = service.get_active()

        self.assertEqual(active.external_id, self.config.external_id)
        self.assertTrue(active.is_active)
        self.assertFalse(created)

    def test_get_active_ignores_inactive(self):
        """Test get_active ignores inactive configs."""
        self.config.is_active = False
        self.config.name = "inactive config"
        self.config.save()

        service = ConfigService()
        active, created = service.get_active()

        self.assertNotEqual(active.external_id, self.config.external_id)
        self.assertTrue(active.is_active)
        self.assertEqual(active.name, "smplFrm")
        self.assertTrue(created)

    def test_get_active_creates_if_none_exist(self):
        """Test get_active creates a config if none exist."""
        Config.objects.all().delete()

        service = ConfigService()
        active, created = service.get_active()

        self.assertIsNotNone(active)
        self.assertTrue(active.is_active)
        self.assertEqual(active.name, "smplFrm")
        self.assertEqual(Config.objects.count(), 1)
        self.assertTrue(created)

    @patch("smplfrm.services.config_service.SMPL_FRM_DISPLAY_DATE", False)
    @patch("smplfrm.services.config_service.SMPL_FRM_DISPLAY_CLOCK", False)
    @patch("smplfrm.services.config_service.SMPL_FRM_IMAGE_REFRESH_INTERVAL", 60000)
    @patch("smplfrm.services.config_service.SMPL_FRM_IMAGE_TRANSITION_TYPE", "fade")
    def test_load_config_uses_env_vars_on_first_creation(self):
        """Test that environment variables override defaults on first creation."""
        Config.objects.all().delete()

        service = ConfigService()
        config = service.load_config()

        self.assertFalse(config.display_date)
        self.assertFalse(config.display_clock)
        self.assertEqual(config.image_refresh_interval, 60000)
        self.assertEqual(config.image_transition_type, "fade")

    def test_load_config_preserves_existing_config(self):
        """Test that existing config is not overridden by environment variables."""
        self.config.display_date = False
        self.config.image_refresh_interval = 45000
        self.config.save()

        service = ConfigService()
        config = service.load_config()

        self.assertFalse(config.display_date)
        self.assertEqual(config.image_refresh_interval, 45000)

    @patch("smplfrm.services.config_service.SMPL_FRM_THEME", FIXTURE_THEME_ID)
    def test_load_config_seeds_theme_from_env_var_on_first_creation(self):
        """A valid SMPL_FRM_THEME seeds a freshly created config."""
        Config.objects.all().delete()

        with registry_with_fixture():
            service = ConfigService()
            config = service.load_config()

        self.assertEqual(config.theme, FIXTURE_THEME_ID)

    @patch("smplfrm.services.config_service.SMPL_FRM_THEME", "classic")
    def test_load_config_falls_back_to_default_for_retired_classic_env_var(self):
        """SMPL_FRM_THEME=classic names a retired theme, so Gallery is seeded."""
        Config.objects.all().delete()

        service = ConfigService()
        config = service.load_config()

        self.assertEqual(config.theme, DEFAULT_THEME_ID)

    @patch("smplfrm.services.config_service.SMPL_FRM_THEME", "not-a-real-theme")
    def test_load_config_falls_back_to_default_for_invalid_env_var(self):
        """An invalid SMPL_FRM_THEME falls back to the default theme."""
        Config.objects.all().delete()

        service = ConfigService()
        config = service.load_config()

        self.assertEqual(config.theme, DEFAULT_THEME_ID)

    def test_load_config_does_not_change_theme_on_existing_config(self):
        """An existing config's theme is left untouched regardless of env var."""
        self.config.theme = FIXTURE_THEME_ID
        self.config.save()

        with (
            registry_with_fixture(),
            patch("smplfrm.services.config_service.SMPL_FRM_THEME", "gallery"),
        ):
            service = ConfigService()
            config = service.load_config()

        self.assertEqual(config.theme, FIXTURE_THEME_ID)

    def test_read_config(self):
        """Test reading a config by external ID."""
        service = ConfigService()
        retrieved = service.read(ext_id=self.config.external_id)
        self.assertEqual(retrieved.external_id, self.config.external_id)
        self.assertTrue(retrieved.display_date)
        self.assertEqual(retrieved.image_refresh_interval, 30000)

    def test_update_config(self):
        """Test updating a config."""
        service = ConfigService()
        self.config.display_date = False
        self.config.image_refresh_interval = 60000

        updated = service.update(self.config)

        self.assertFalse(updated.display_date)
        self.assertEqual(updated.image_refresh_interval, 60000)

        retrieved = Config.objects.get(external_id=self.config.external_id)
        self.assertFalse(retrieved.display_date)
        self.assertEqual(retrieved.image_refresh_interval, 60000)


class TestIsPresetName(TestCase):
    """Test suite for is_preset_name()."""

    def test_names_of_built_in_presets(self):
        for name in ["smplFrm", "smplFrm Info", "smplFrm Media", "smplFrm Minimal"]:
            self.assertTrue(is_preset_name(name), name)

    def test_other_names_are_not_presets(self):
        for name in ["custom-20260101", "smplFrmX", "my smplFrm", ""]:
            self.assertFalse(is_preset_name(name), name)


class TestSyncPresets(TestCase):
    """Test suite for ConfigService.sync_presets()."""

    def setUp(self):
        self.service = ConfigService()

    def test_sync_presets_creates_all_presets(self):
        """Test that sync_presets creates all preset configs."""
        self.service.sync_presets()

        expected = [
            "smplFrm",
            "smplFrm Info",
            "smplFrm Media",
            "smplFrm Minimal",
        ]
        names = list(Config.objects.order_by("name").values_list("name", flat=True))
        self.assertEqual(names, expected)

    def test_sync_presets_does_not_recreate_the_old_default_name(self):
        """After the rename, startup finds the renamed row and adds no twin."""
        self.service.sync_presets()
        renamed = Config.objects.get(name="smplFrm")

        self.service.sync_presets()

        self.assertEqual(Config.objects.get(name="smplFrm").pk, renamed.pk)
        self.assertFalse(Config.objects.filter(name="smplFrm Default").exists())

    def test_sync_presets_sets_correct_values(self):
        """Test that preset field values match JSON definitions."""
        self.service.sync_presets()

        minimal = Config.objects.get(name="smplFrm Minimal")
        self.assertFalse(minimal.display_date)
        self.assertFalse(minimal.display_clock)
        self.assertFalse(minimal.is_active)

        info = Config.objects.get(name="smplFrm Info")
        self.assertTrue(info.display_date)
        self.assertTrue(info.display_clock)
        self.assertFalse(info.is_active)

    def test_sync_presets_sets_theme_from_json(self):
        """Every preset JSON defines theme, and sync_presets applies it."""
        self.service.sync_presets()

        for name in [
            "smplFrm",
            "smplFrm Info",
            "smplFrm Media",
            "smplFrm Minimal",
        ]:
            config = Config.objects.get(name=name)
            self.assertEqual(config.theme, DEFAULT_THEME_ID)

    def test_sync_presets_idempotent(self):
        """Test that running sync_presets twice does not create duplicates."""
        self.service.sync_presets()
        count_after_first = Config.objects.count()

        self.service.sync_presets()
        count_after_second = Config.objects.count()

        self.assertEqual(count_after_first, count_after_second)

    def test_sync_presets_updates_changed_values(self):
        """Test that sync_presets updates a preset when its DB value differs from JSON."""
        self.service.sync_presets()

        # Simulate a manual DB change that diverges from the JSON
        minimal = Config.objects.get(name="smplFrm Minimal")
        minimal.display_date = True
        minimal.save()

        # Re-sync should restore the JSON value
        self.service.sync_presets()

        minimal.refresh_from_db()
        self.assertFalse(minimal.display_date)


class TestConfigList(TestCase):
    """Test suite for ConfigService.list()."""

    def test_list_returns_system_managed_first(self):
        """Test that list returns active first, then managed, then custom."""
        Config.objects.all().delete()
        Config.objects.create(name="custom-20260101", is_active=True)
        Config.objects.create(name="smplFrm", is_active=False)
        Config.objects.create(name="smplFrm Minimal", is_active=False)
        Config.objects.create(name="custom-20260202", is_active=False)

        service = ConfigService()
        names = [c.name for c in service.list()]

        self.assertEqual(names[0], "custom-20260101")  # active first
        self.assertEqual(names[1], "smplFrm")  # managed
        self.assertEqual(names[2], "smplFrm Minimal")  # managed
        self.assertEqual(names[3], "custom-20260202")  # custom last

    def test_list_excludes_deleted(self):
        """Test that list excludes soft-deleted configs."""
        Config.objects.all().delete()
        Config.objects.create(name="active", is_active=True)
        Config.objects.create(name="deleted", is_active=False, deleted=True)

        service = ConfigService()
        self.assertEqual(service.list().count(), 1)


class TestApplyPreset(TestCase):
    """Test suite for ConfigService.apply_preset()."""

    def setUp(self):
        Config.objects.all().delete()
        self.service = ConfigService()
        self.active = Config.objects.create(
            name="smplFrm",
            is_active=True,
            display_date=True,
            display_clock=True,
        )

    def test_apply_creates_copy_of_active_config(self):
        """Test that apply creates a custom copy of the active system-managed config."""
        result = self.service.apply_preset()

        self.assertTrue(result.name.startswith("custom-"))
        self.assertTrue(result.is_active)
        self.assertTrue(result.display_date)
        self.assertTrue(result.display_clock)

        self.active.refresh_from_db()
        self.assertFalse(self.active.is_active)

    def test_apply_preserves_theme(self):
        """Theme must be copied, or editing settings on a preset silently resets it."""
        self.active.theme = FIXTURE_THEME_ID
        self.active.save()

        result = self.service.apply_preset()

        self.assertEqual(result.theme, FIXTURE_THEME_ID)

    def test_apply_raises_when_active_is_custom(self):
        """Test that apply raises ValueError when active config is custom."""
        self.active.name = "custom-existing"
        self.active.save()

        with self.assertRaises(ValueError):
            self.service.apply_preset()

    def test_apply_raises_when_limit_exceeded(self):
        """Test that apply raises ValueError when config limit is reached."""
        for i in range(CONFIG_LIMIT - 1):
            Config.objects.create(name=f"filler-{i}", is_active=False)

        with self.assertRaises(ValueError):
            self.service.apply_preset()


class TestActivate(TestCase):
    """Test suite for ConfigService.activate()."""

    def setUp(self):
        Config.objects.all().delete()
        self.service = ConfigService()
        self.active = Config.objects.create(
            name="smplFrm",
            is_active=True,
        )
        self.other = Config.objects.create(
            name="smplFrm Minimal",
            is_active=False,
        )

    def test_activate_swaps_active_config(self):
        """Test that activate deactivates current and activates target."""
        result = self.service.activate(self.other.external_id)

        self.assertTrue(result.is_active)
        self.assertEqual(result.external_id, self.other.external_id)

        self.active.refresh_from_db()
        self.assertFalse(self.active.is_active)

    def test_activate_same_config(self):
        """Test that activating the already-active config is a no-op."""
        result = self.service.activate(self.active.external_id)

        self.assertTrue(result.is_active)
        self.assertEqual(Config.objects.filter(is_active=True).count(), 1)
