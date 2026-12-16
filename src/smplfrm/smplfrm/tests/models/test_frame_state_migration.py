"""The migration that adds frame states gives existing frames a pending state.

Runs the real migration with Django's MigrationExecutor: the database is
moved back to the migration before it, frames are saved with the old
state's model, and the migration is applied and then reversed.
"""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

APP = "smplfrm"
BEFORE = [(APP, "0018_frame")]
AFTER = [(APP, "0019_frame_state")]


class TestFrameStateMigration(TransactionTestCase):
    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        # Leave the database fully migrated for the tests that run next.
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_each_live_frame_gets_one_pending_state_and_reverse_runs(self):
        old_apps = self.migrate(BEFORE)
        Frame = old_apps.get_model(APP, "Frame")
        Frame.objects.all().delete()
        live = Frame.objects.create(name="Kitchen", credential_hash="a" * 64)
        Frame.objects.create(name="Hall", credential_hash="b" * 64, deleted=True)

        new_apps = self.migrate(AFTER)
        FrameState = new_apps.get_model(APP, "FrameState")
        states = list(FrameState.objects.all())
        self.assertEqual([state.frame_id for state in states], [live.pk])
        self.assertEqual(states[0].state, "pending")
        self.assertIsNone(states[0].approved_at)
        self.assertEqual(len(states[0].external_id), 16)
        self.assertIsNotNone(states[0].created)

        # Going back must not fail, and the frame is kept.
        old_apps = self.migrate(BEFORE)
        Frame = old_apps.get_model(APP, "Frame")
        self.assertTrue(Frame.objects.filter(pk=live.pk).exists())
