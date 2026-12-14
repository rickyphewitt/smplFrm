"""Celery beat scheduler that also writes the beat heartbeat.

Set as CELERY_BEAT_SCHEDULER in settings.py. It is django-celery-beat's
DatabaseScheduler plus one heartbeat write per tick, so the heartbeat stops
when the tick loop stops, not only when the process exits.
"""

from django_celery_beat.models import PeriodicTask
from django_celery_beat.schedulers import DatabaseScheduler

from smplfrm.services.health_service import BEAT, HeartbeatWriter

# The nightly rescan's key in CELERY_BEAT_SCHEDULE (settings.py).
RESCAN_LIBRARY_ENTRY = "rescan-library"


class HeartbeatScheduler(DatabaseScheduler):
    def __init__(self, *args, **kwargs):
        self._heartbeat = HeartbeatWriter(BEAT)
        super().__init__(*args, **kwargs)

    def setup_schedule(self):
        """Load the schedule, without a rescan entry that was turned off.

        Beat saves each CELERY_BEAT_SCHEDULE entry as a database row and keeps
        running it after it leaves the dict. An empty
        SMPL_FRM_LIBRARY_RESCAN_SCHEDULE drops the entry from the dict, so its
        old row is deleted here, before the schedule is read.
        """
        if RESCAN_LIBRARY_ENTRY not in self.app.conf.beat_schedule:
            PeriodicTask.objects.filter(name=RESCAN_LIBRARY_ENTRY).delete()
        super().setup_schedule()

    def tick(self, *args, **kwargs):
        self._heartbeat.beat()
        return super().tick(*args, **kwargs)
