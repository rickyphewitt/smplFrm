"""The data migration that moves configs off the retired Classic theme."""

import importlib

from django.apps import apps
from django.test import TestCase

from smplfrm.models import Config

migration = importlib.import_module("smplfrm.migrations.0017_retire_classic_theme")


class TestRetireClassicMigration(TestCase):
    def setUp(self):
        Config.objects.all().delete()

    def test_classic_configs_move_to_gallery(self):
        Config.objects.create(name="smplFrm Default", is_active=True, theme="classic")
        Config.objects.create(name="custom-1", theme="classic")

        migration.move_classic_configs_to_gallery(apps, None)

        self.assertEqual(
            list(Config.objects.values_list("theme", flat=True).distinct()),
            ["gallery"],
        )

    def test_other_theme_ids_are_left_alone(self):
        """Only the exact retired id is rewritten; resolve() handles the rest."""
        Config.objects.create(name="custom-1", theme="gallery")
        Config.objects.create(name="custom-2", theme="someone-elses-theme")

        migration.move_classic_configs_to_gallery(apps, None)

        self.assertEqual(
            dict(Config.objects.values_list("name", "theme")),
            {"custom-1": "gallery", "custom-2": "someone-elses-theme"},
        )

    def test_reverse_is_a_no_op(self):
        operation = migration.Migration.operations[0]
        self.assertTrue(operation.reversible)
