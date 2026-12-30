"""The daily job that deletes the rows of ended sessions."""

from datetime import timedelta

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.utils import timezone

from smplfrm.models import LoginSession
from smplfrm.services.session_service import SessionService
from smplfrm.tasks import clear_expired_sessions

pytestmark = pytest.mark.django_db


def test_removes_ended_sessions_and_keeps_a_live_one():
    user = User.objects.create(username="owner@example.com")
    for _ in range(3):
        session, _ = SessionService().start(user, "", "")
        LoginSession.objects.filter(pk=session.pk).update(
            last_seen=timezone.now() - timedelta(days=8)
        )
    live, _ = SessionService().start(user, "", "")

    clear_expired_sessions()

    assert list(LoginSession.objects.values_list("pk", flat=True)) == [live.pk]


def test_also_clears_expired_rows_of_djangos_own_session_table():
    Session.objects.create(
        session_key="expired",
        session_data="x",
        expire_date=timezone.now() - timedelta(days=1),
    )
    Session.objects.create(
        session_key="current",
        session_data="x",
        expire_date=timezone.now() + timedelta(days=1),
    )

    clear_expired_sessions()

    assert list(Session.objects.values_list("session_key", flat=True)) == ["current"]


def test_runs_every_day():
    entry = settings.CELERY_BEAT_SCHEDULE["clear-expired-sessions"]

    assert entry["task"] == "clear_expired_sessions"
    assert entry["task"] == clear_expired_sessions.name
    assert entry["schedule"].remaining_estimate  # a crontab, not a fixed interval
    assert len(entry["schedule"].hour) == 1 and len(entry["schedule"].minute) == 1
