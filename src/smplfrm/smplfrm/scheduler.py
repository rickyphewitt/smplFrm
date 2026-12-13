"""Celery beat scheduler that also writes the beat heartbeat (#323).

Set as CELERY_BEAT_SCHEDULER in settings.py. It is django-celery-beat's
DatabaseScheduler plus one heartbeat write per tick, so the heartbeat stops
when the tick loop stops, not only when the process exits.
"""

from django_celery_beat.schedulers import DatabaseScheduler

from smplfrm.services.health_service import BEAT, HeartbeatWriter


class HeartbeatScheduler(DatabaseScheduler):
    def __init__(self, *args, **kwargs):
        self._heartbeat = HeartbeatWriter(BEAT)
        super().__init__(*args, **kwargs)

    def tick(self, *args, **kwargs):
        self._heartbeat.beat()
        return super().tick(*args, **kwargs)
