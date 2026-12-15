"""The data migration that moves configs off the retired Classic theme.

Runs the real migration with Django's MigrationExecutor: the database is
moved back to the migration before it, configs are saved with the old
state's model, and the migration is applied and then reversed.
"""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

APP = "smplfrm"
BEFORE = [(APP, "0016_library_filter")]
AFTER = [(APP, "0017_retire_classic_theme")]


class TestRetireClassicMigration(TransactionTestCase):
    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        # Leave the database fully migrated for the tests that run next.
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_forward_moves_only_classic_configs_and_reverse_runs(self):
        old_apps = self.migrate(BEFORE)
        Config = old_apps.get_model(APP, "Config")
        Config.objects.all().delete()
        Config.objects.create(name="smplFrm Default", is_active=True, theme="classic")
        Config.objects.create(name="custom-1", theme="classic")
        Config.objects.create(name="custom-2", theme="someone-elses-theme")

        new_apps = self.migrate(AFTER)
        Config = new_apps.get_model(APP, "Config")
        self.assertEqual(
            dict(Config.objects.values_list("name", "theme")),
            {
                "smplFrm Default": "gallery",
                "custom-1": "gallery",
                # Only the exact retired id is rewritten; resolve() handles
                # any other unknown id at read time.
                "custom-2": "someone-elses-theme",
            },
        )

        # Going back must not fail, and leaves the configs on Gallery.
        old_apps = self.migrate(BEFORE)
        Config = old_apps.get_model(APP, "Config")
        self.assertEqual(Config.objects.get(name="custom-1").theme, "gallery")
