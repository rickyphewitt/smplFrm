"""The migration that moves the library filter onto the active config.

Runs the real migration with Django's MigrationExecutor: the database is
moved back to the migration before it, the old filtering switch and active
filter are saved with the old models, and the migration is applied and then
reversed.
"""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

APP = "smplfrm"
BEFORE = [(APP, "0019_frame_state")]
AFTER = [(APP, "0020_config_library_filter")]


class TestConfigLibraryFilterMigration(TransactionTestCase):
    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        # Leave the database fully migrated for the tests that run next.
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def seed(self, filtering_on, with_active_filter, config_name="smplFrm Default"):
        """Old-style state: the switch, one active filter, an active config."""
        apps = self.migrate(BEFORE)
        Config = apps.get_model(APP, "Config")
        LibraryFilter = apps.get_model(APP, "LibraryFilter")
        LibraryFilterSettings = apps.get_model(APP, "LibraryFilterSettings")
        Config.objects.all().delete()
        LibraryFilter.objects.all().delete()
        LibraryFilterSettings.objects.all().delete()
        LibraryFilterSettings.objects.create(enabled=filtering_on)
        config = Config.objects.create(name=config_name, is_active=True)
        Config.objects.create(name="custom-1")
        LibraryFilter.objects.create(name="idle")
        active = None
        if with_active_filter:
            active = LibraryFilter.objects.create(name="frame", is_active=True)
        return config, active

    def config_after(self, config):
        Config = self.migrate(AFTER).get_model(APP, "Config")
        return Config.objects.get(pk=config.pk)

    def old_state(self):
        """(filtering on, active filter name) after migrating back."""
        apps = self.migrate(BEFORE)
        switch = apps.get_model(APP, "LibraryFilterSettings").objects.get()
        active = apps.get_model(APP, "LibraryFilter").objects.filter(is_active=True)
        return switch.enabled, [f.name for f in active]

    def test_filtering_on_links_the_active_filter_even_on_a_preset(self):
        config, active = self.seed(filtering_on=True, with_active_filter=True)

        after = self.config_after(config)

        self.assertEqual(after.library_filter_id, active.pk)
        self.assertTrue(after.library_filter_enabled)
        self.assertEqual(after.name, "smplFrm Default")
        self.assertEqual(self.old_state(), (True, ["frame"]))

    def test_filtering_off_keeps_the_link_with_the_switch_off(self):
        config, active = self.seed(filtering_on=False, with_active_filter=True)

        after = self.config_after(config)

        self.assertEqual(after.library_filter_id, active.pk)
        self.assertFalse(after.library_filter_enabled)
        self.assertEqual(self.old_state(), (False, ["frame"]))

    def test_filtering_on_with_no_active_filter_has_the_switch_on_and_no_link(self):
        # It showed no photos before; with no link it shows every photo.
        config, _ = self.seed(filtering_on=True, with_active_filter=False)

        after = self.config_after(config)

        self.assertIsNone(after.library_filter_id)
        self.assertTrue(after.library_filter_enabled)
        self.assertEqual(self.old_state(), (True, []))

    def test_other_configs_are_left_without_a_filter(self):
        config, _ = self.seed(filtering_on=True, with_active_filter=True)

        Config = self.migrate(AFTER).get_model(APP, "Config")

        other = Config.objects.exclude(pk=config.pk).get()
        self.assertIsNone(other.library_filter_id)
        self.assertFalse(other.library_filter_enabled)

    def test_a_database_with_no_config_and_no_filters_migrates(self):
        apps = self.migrate(BEFORE)
        apps.get_model(APP, "Config").objects.all().delete()
        apps.get_model(APP, "LibraryFilter").objects.all().delete()
        apps.get_model(APP, "LibraryFilterSettings").objects.all().delete()

        Config = self.migrate(AFTER).get_model(APP, "Config")

        self.assertFalse(Config.objects.exists())
        self.migrate(BEFORE)
