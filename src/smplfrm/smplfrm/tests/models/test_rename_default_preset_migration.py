"""The migration that renames the built-in preset "smplFrm Default" to "smplFrm".

Runs the real migration with Django's MigrationExecutor: the database is
moved back to the migration before it, configs are saved with the old
state's model, and the migration is applied and then reversed.
"""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from smplfrm.services.config_service import ConfigService, is_preset_name

APP = "smplfrm"
BEFORE = [(APP, "0021_frame_group")]
AFTER = [(APP, "0022_rename_default_preset")]


class TestRenameDefaultPresetMigration(TransactionTestCase):
    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        # Leave the database fully migrated for the tests that run next.
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def old_models(self):
        apps = self.migrate(BEFORE)
        Config = apps.get_model(APP, "Config")
        Config.objects.all().delete()
        return apps, Config

    def names(self, apps):
        Config = apps.get_model(APP, "Config")
        return sorted(Config.objects.values_list("name", flat=True))

    def test_rename_keeps_the_row_its_edits_and_its_group_links(self):
        apps, Config = self.old_models()
        preset = Config.objects.create(
            name="smplFrm Default",
            is_active=True,
            theme="gallery",
            display_clock=False,
            image_refresh_interval=12345,
        )
        Config.objects.create(name="smplFrm Info")
        Config.objects.create(name="custom-1")
        group = apps.get_model(APP, "FrameGroup").objects.create(
            name="Kitchen", config=preset
        )

        new_apps = self.migrate(AFTER)

        Config = new_apps.get_model(APP, "Config")
        after = Config.objects.get(pk=preset.pk)
        self.assertEqual(after.name, "smplFrm")
        self.assertTrue(after.is_active)
        self.assertEqual(after.theme, "gallery")
        self.assertFalse(after.display_clock)
        self.assertEqual(after.image_refresh_interval, 12345)
        self.assertEqual(after.external_id, preset.external_id)
        FrameGroup = new_apps.get_model(APP, "FrameGroup")
        self.assertEqual(FrameGroup.objects.get(pk=group.pk).config_id, preset.pk)
        self.assertEqual(self.names(new_apps), ["custom-1", "smplFrm", "smplFrm Info"])

    def test_user_config_named_smplfrm_is_moved_aside_and_survives_the_sync(self):
        apps, Config = self.old_models()
        preset = Config.objects.create(name="smplFrm Default")
        mine = Config.objects.create(
            name="smplFrm",
            is_active=True,
            display_clock=False,
            image_refresh_interval=999,
            plugins=["weather"],
            description="mine",
        )
        group = apps.get_model(APP, "FrameGroup").objects.create(
            name="Kitchen", config=mine
        )

        with self.assertLogs(
            "smplfrm.migrations.0022_rename_default_preset", level="WARNING"
        ) as logs:
            new_apps = self.migrate(AFTER)
        # The startup sync runs after every migrate; it must not touch the
        # user's config.
        ConfigService().sync_presets()

        self.assertIn("renamed it to 'custom-smplFrm'", logs.output[0])
        Config = new_apps.get_model(APP, "Config")
        kept = Config.objects.get(pk=mine.pk)
        self.assertEqual(kept.name, "custom-smplFrm")
        self.assertFalse(is_preset_name(kept.name))
        self.assertTrue(kept.is_active)
        self.assertFalse(kept.display_clock)
        self.assertEqual(kept.image_refresh_interval, 999)
        self.assertEqual(kept.plugins, ["weather"])
        self.assertEqual(kept.description, "mine")
        FrameGroup = new_apps.get_model(APP, "FrameGroup")
        self.assertEqual(FrameGroup.objects.get(pk=group.pk).config_id, mine.pk)
        self.assertEqual(Config.objects.get(name="smplFrm").pk, preset.pk)
        self.assertFalse(Config.objects.filter(name="smplFrm Default").exists())
        self.assertEqual(
            sorted(Config.objects.values_list("name", flat=True)),
            [
                "custom-smplFrm",
                "smplFrm",
                "smplFrm Info",
                "smplFrm Media",
                "smplFrm Minimal",
            ],
        )

    def test_moved_aside_user_config_can_be_edited_and_deleted(self):
        apps, Config = self.old_models()
        Config.objects.create(name="smplFrm Default")
        mine = Config.objects.create(name="smplFrm", display_clock=False)
        self.migrate(AFTER)
        ConfigService().sync_presets()
        service = ConfigService()

        moved = service.read(mine.external_id)
        updated = service.update(moved, {"display_clock": True})
        service.delete(mine.external_id)

        self.assertEqual(moved.name, "custom-smplFrm")
        self.assertTrue(updated.display_clock)
        self.assertFalse(Config.objects.filter(pk=mine.pk).exists())

    def test_taken_names_include_soft_deleted_configs(self):
        apps, Config = self.old_models()
        Config.objects.create(name="smplFrm Default")
        mine = Config.objects.create(name="smplFrm")
        Config.objects.create(name="custom-smplFrm", deleted=True)

        new_apps = self.migrate(AFTER)

        Config = new_apps.get_model(APP, "Config")
        self.assertEqual(Config.objects.get(pk=mine.pk).name, "custom-smplFrm-2")

    def test_soft_deleted_smplfrm_config_is_moved_and_stays_deleted(self):
        apps, Config = self.old_models()
        Config.objects.create(name="smplFrm Default")
        gone = Config.objects.create(name="smplFrm", deleted=True)

        new_apps = self.migrate(AFTER)

        Config = new_apps.get_model(APP, "Config")
        moved = Config.objects.get(pk=gone.pk)
        self.assertEqual(moved.name, "custom-smplFrm")
        self.assertTrue(moved.deleted)
        self.assertFalse(Config.objects.get(name="smplFrm").deleted)

    def test_names_that_differ_only_in_case_are_left_alone_and_stay_custom(self):
        apps, Config = self.old_models()
        preset = Config.objects.create(name="smplFrm Default")
        Config.objects.create(name="SMPLFRM")
        Config.objects.create(name="smplfrm")

        new_apps = self.migrate(AFTER)

        Config = new_apps.get_model(APP, "Config")
        self.assertEqual(Config.objects.get(pk=preset.pk).name, "smplFrm")
        for name in ("SMPLFRM", "smplfrm"):
            self.assertTrue(Config.objects.filter(name=name).exists())
            self.assertFalse(is_preset_name(name))

    def test_going_back_and_forward_leaves_a_custom_copy_of_the_preset(self):
        apps, Config = self.old_models()
        preset = Config.objects.create(name="smplFrm Default", is_active=True)
        self.migrate(AFTER)
        self.migrate(BEFORE)
        # The startup sync after the reverse creates a second "smplFrm".
        ConfigService().sync_presets()

        new_apps = self.migrate(AFTER)

        Config = new_apps.get_model(APP, "Config")
        self.assertEqual(Config.objects.get(pk=preset.pk).name, "smplFrm")
        self.assertEqual(Config.objects.filter(name="custom-smplFrm").count(), 1)

    def test_moved_aside_name_skips_names_that_are_taken(self):
        apps, Config = self.old_models()
        Config.objects.create(name="smplFrm Default")
        mine = Config.objects.create(name="smplFrm")
        Config.objects.create(name="custom-smplFrm")
        Config.objects.create(name="custom-smplFrm-2")

        new_apps = self.migrate(AFTER)

        Config = new_apps.get_model(APP, "Config")
        self.assertEqual(Config.objects.get(pk=mine.pk).name, "custom-smplFrm-3")

    def test_reverse_leaves_the_moved_aside_user_config_alone(self):
        apps, Config = self.old_models()
        preset = Config.objects.create(name="smplFrm Default")
        mine = Config.objects.create(name="smplFrm")
        self.migrate(AFTER)

        old_apps = self.migrate(BEFORE)

        Config = old_apps.get_model(APP, "Config")
        self.assertEqual(Config.objects.get(pk=preset.pk).name, "smplFrm Default")
        self.assertEqual(Config.objects.get(pk=mine.pk).name, "custom-smplFrm")

    def test_renamed_or_deleted_preset_is_left_alone(self):
        apps, Config = self.old_models()
        Config.objects.create(name="custom-1", is_active=True)
        Config.objects.create(name="smplFrm Info")

        new_apps = self.migrate(AFTER)

        self.assertEqual(self.names(new_apps), ["custom-1", "smplFrm Info"])

    def test_reverse_restores_the_old_name_when_it_is_free(self):
        apps, Config = self.old_models()
        preset = Config.objects.create(name="smplFrm Default", is_active=True)
        self.migrate(AFTER)

        old_apps = self.migrate(BEFORE)

        Config = old_apps.get_model(APP, "Config")
        self.assertEqual(Config.objects.get(pk=preset.pk).name, "smplFrm Default")

    def test_reverse_keeps_a_config_when_the_old_name_is_taken(self):
        apps, Config = self.old_models()
        Config.objects.create(name="smplFrm Default")
        # In the new state a second config takes the old name.
        new_apps = self.migrate(AFTER)
        Config = new_apps.get_model(APP, "Config")
        Config.objects.create(name="smplFrm Default")

        old_apps = self.migrate(BEFORE)

        self.assertEqual(self.names(old_apps), ["smplFrm", "smplFrm Default"])
