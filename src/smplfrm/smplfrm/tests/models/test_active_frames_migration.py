"""The upgrade makes every live pending frame active, and creates the admin group.

Runs the real migration with Django's MigrationExecutor: the database is moved
back to the migration before it, frames are saved with the old models, and the
migration is applied. Frames that exist before the upgrade have been reading
photos all along; this keeps them reading photos once new browsers have to be
approved.
"""

from datetime import timedelta

from django.contrib.auth.models import Group
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone

from smplfrm.services.frame_service import FrameService, hash_credential

APP = "smplfrm"
BEFORE = [(APP, "0024_setup_tables")]
AFTER = [(APP, "0025_admin_group_and_active_frames")]


class TestActiveFramesMigration(TransactionTestCase):
    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def tearDown(self):
        # Leave the database fully migrated for the tests that run next.
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def make_frame(self, apps, name, state, deleted=False, credential=None):
        """A frame with one state row, made with the models of the old schema."""
        Frame = apps.get_model(APP, "Frame")
        FrameState = apps.get_model(APP, "FrameState")
        frame = Frame.objects.create(
            name=name,
            credential_hash=hash_credential(credential or name),
            deleted=deleted,
        )
        FrameState.objects.create(frame=frame, state=state)
        return frame

    def newest(self, apps, frame):
        FrameState = apps.get_model(APP, "FrameState")
        return (
            FrameState.objects.filter(frame_id=frame.pk, deleted=False)
            .order_by("-created", "-pk")
            .first()
        )

    def test_each_kind_of_frame_ends_in_the_right_state(self):
        old_apps = self.migrate(BEFORE)
        Frame = old_apps.get_model(APP, "Frame")
        Frame.objects.all().delete()
        pending = self.make_frame(old_apps, "Pending", "pending")
        long_unseen = self.make_frame(old_apps, "Long unseen", "pending")
        old_apps.get_model(APP, "FrameState").objects.filter(
            frame_id=long_unseen.pk
        ).update(created=timezone.now() - timedelta(days=900))
        active = self.make_frame(old_apps, "Active", "active")
        blocked = self.make_frame(old_apps, "Blocked", "blocked")
        removed = self.make_frame(old_apps, "Removed", "pending", deleted=True)
        count_before = {
            frame.pk: old_apps.get_model(APP, "FrameState")
            .objects.filter(frame_id=frame.pk)
            .count()
            for frame in (pending, long_unseen, active, blocked, removed)
        }

        before = timezone.now()
        new_apps = self.migrate(AFTER)

        FrameState = new_apps.get_model(APP, "FrameState")
        for frame in (pending, long_unseen):
            newest = self.newest(new_apps, frame)
            self.assertEqual(newest.state, "active", frame.name)
            self.assertGreaterEqual(newest.approved_at, before)
            self.assertEqual(
                FrameState.objects.filter(frame_id=frame.pk).count(),
                count_before[frame.pk] + 1,
                frame.name,
            )
        # The ones that must not change have no new row.
        for frame, state in ((active, "active"), (blocked, "blocked")):
            self.assertEqual(self.newest(new_apps, frame).state, state, frame.name)
            self.assertEqual(
                FrameState.objects.filter(frame_id=frame.pk).count(),
                count_before[frame.pk],
                frame.name,
            )
        self.assertEqual(self.newest(new_apps, removed).state, "pending")
        self.assertEqual(
            FrameState.objects.filter(frame_id=removed.pk).count(),
            count_before[removed.pk],
        )

    def test_no_frame_answers_from_a_pending_copy_in_the_cache(self):
        old_apps = self.migrate(BEFORE)
        old_apps.get_model(APP, "Frame").objects.all().delete()
        frame, credential = FrameService().register("Browser", "10.0.0.1")
        # An earlier request leaves the frame in the cache as pending.
        cached = FrameService().from_credential(credential)
        self.assertEqual(cached.current_state.state, "pending")

        self.migrate(AFTER)

        fresh = FrameService().from_credential(credential)
        self.assertEqual(fresh.current_state.state, "active")

    def test_a_frame_with_no_state_row_is_left_alone(self):
        old_apps = self.migrate(BEFORE)
        Frame = old_apps.get_model(APP, "Frame")
        Frame.objects.all().delete()
        bare = Frame.objects.create(name="Bare", credential_hash="b" * 64)

        new_apps = self.migrate(AFTER)

        FrameState = new_apps.get_model(APP, "FrameState")
        self.assertFalse(FrameState.objects.filter(frame_id=bare.pk).exists())

    def test_an_empty_frame_table_migrates(self):
        old_apps = self.migrate(BEFORE)
        old_apps.get_model(APP, "Frame").objects.all().delete()

        self.migrate(AFTER)

    def test_the_admin_group_exists_afterwards_and_is_not_made_twice(self):
        self.migrate(BEFORE)
        self.migrate(AFTER)
        self.assertEqual(Group.objects.filter(name="admin").count(), 1)

        self.migrate(BEFORE)
        self.migrate(AFTER)

        self.assertEqual(Group.objects.filter(name="admin").count(), 1)

    def test_the_admin_role_has_its_group_and_one_public_id(self):
        from accounts.models import Role

        self.migrate(BEFORE)
        self.migrate(AFTER)
        self.migrate(BEFORE)
        self.migrate(AFTER)

        roles = Role.objects.filter(group__name="admin")
        self.assertEqual(roles.count(), 1)
        self.assertEqual(len(roles.get().external_id), 16)

    def test_going_back_runs_and_keeps_the_frames(self):
        self.migrate(AFTER)

        old_apps = self.migrate(BEFORE)

        self.assertIsNotNone(old_apps.get_model(APP, "Frame"))
