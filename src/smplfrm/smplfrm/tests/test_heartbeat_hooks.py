"""The worker and beat hooks that write the /ready heartbeats (#323)."""

from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase

from smplfrm import celery as smplfrm_celery
from smplfrm.scheduler import HeartbeatScheduler
from smplfrm.services.health_service import BEAT, WORKER


class TestWorkerHeartbeatHook(SimpleTestCase):
    def setUp(self):
        smplfrm_celery._worker_heartbeat = None

    def tearDown(self):
        smplfrm_celery._worker_heartbeat = None

    def test_heartbeat_sent_writes_the_worker_key(self):
        with mock.patch("smplfrm.services.health_service._redis_client") as client:
            from celery.signals import heartbeat_sent

            heartbeat_sent.send(sender=None)
        key, _value = client.return_value.set.call_args.args
        self.assertEqual(key, WORKER)


class TestBeatScheduler(SimpleTestCase):
    def test_settings_use_the_heartbeat_scheduler(self):
        self.assertEqual(
            settings.CELERY_BEAT_SCHEDULER, "smplfrm.scheduler.HeartbeatScheduler"
        )

    def test_tick_writes_the_beat_key_then_ticks(self):
        scheduler = HeartbeatScheduler.__new__(HeartbeatScheduler)
        scheduler._heartbeat = mock.Mock()
        with mock.patch(
            "django_celery_beat.schedulers.DatabaseScheduler.tick", return_value=5
        ) as parent_tick:
            self.assertEqual(scheduler.tick(), 5)
        scheduler._heartbeat.beat.assert_called_once_with()
        parent_tick.assert_called_once()

    def test_writer_uses_the_beat_key(self):
        with mock.patch(
            "django_celery_beat.schedulers.DatabaseScheduler.__init__",
            return_value=None,
        ):
            scheduler = HeartbeatScheduler(app=mock.Mock())
        self.assertEqual(scheduler._heartbeat._key, BEAT)
