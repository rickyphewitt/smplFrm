"""The session service: making, finding, using and clearing sessions."""

from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from smplfrm.models import LoginSession, UserProfile
from smplfrm.services.session_service import (
    COOKIE_RESEND_INTERVAL,
    HARD_STOP,
    IDLE_TIMEOUT,
    MAX_LIVE_SESSIONS,
    WRITE_INTERVAL,
    SessionService,
    cookie_max_age,
    hash_token,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def user():
    return User.objects.create(username="owner@example.com")


@pytest.fixture
def service():
    return SessionService()


def age(session, **how_long):
    """Makes a session look as if it was last used `how_long` ago."""
    LoginSession.objects.filter(pk=session.pk).update(
        last_seen=timezone.now() - timedelta(**how_long)
    )


class TestStart:
    def test_returns_the_cookie_value_and_stores_only_its_hash(self, service, user):
        session, token = service.start(user, "10.0.0.1", "Agent")

        assert len(token) == 43
        assert session.token_hash == hash_token(token)
        assert token not in {
            *LoginSession.objects.values_list("token_hash", "external_id")[0]
        }
        assert len(session.external_id) == 16

    def test_records_address_and_agent_cut_to_their_limits(self, service, user):
        session, _ = service.start(user, "1" * 60, "a" * 300)

        assert len(session.ip) == 45
        assert len(session.user_agent) == 255

    def test_two_sessions_never_share_a_cookie_value(self, service, user):
        _, first = service.start(user, "", "")
        _, second = service.start(user, "", "")

        assert first != second

    def test_gives_the_user_a_public_id(self, service, user):
        service.start(user, "", "")
        service.start(user, "", "")

        assert UserProfile.objects.filter(user=user).count() == 1

    def test_deletes_the_session_it_replaces(self, service, user):
        _, old = service.start(user, "", "")

        service.start(user, "", "", replacing_token=old)

        assert LoginSession.objects.count() == 1
        assert service.find(old) is None

    def test_a_replaced_session_frees_a_place_at_the_cap(self, service, user):
        tokens = [service.start(user, "", "")[1] for _ in range(MAX_LIVE_SESSIONS)]

        service.start(user, "", "", replacing_token=tokens[-1])

        assert all(service.find(token) for token in tokens[:-1])
        assert LoginSession.objects.count() == MAX_LIVE_SESSIONS

    def test_at_the_cap_the_least_recently_used_session_goes(self, service, user):
        sessions = [service.start(user, "", "") for _ in range(MAX_LIVE_SESSIONS)]
        age(sessions[7][0], hours=5)

        service.start(user, "", "")

        assert service.find(sessions[7][1]) is None
        assert LoginSession.objects.count() == MAX_LIVE_SESSIONS

    def test_ended_sessions_do_not_count_toward_the_cap(self, service, user):
        for _ in range(MAX_LIVE_SESSIONS):
            session, _ = service.start(user, "", "")
            age(session, days=8)

        service.start(user, "", "")

        assert LoginSession.objects.count() == MAX_LIVE_SESSIONS + 1


class TestEnd:
    def test_deletes_the_row_so_the_cookie_stops_working(self, service, user):
        session, token = service.start(user, "", "")

        service.end(session)

        assert not LoginSession.objects.filter(pk=session.pk).exists()
        assert service.find(token) is None

    def test_leaves_the_users_other_sessions(self, service, user):
        first, _ = service.start(user, "", "")
        _, other_token = service.start(user, "", "")

        service.end(first)

        assert service.find(other_token) is not None


class TestFind:
    def test_finds_a_live_session_with_its_user(self, service, user):
        session, token = service.start(user, "", "")

        found = service.find(token)

        assert found.pk == session.pk
        assert found.user == user

    @pytest.mark.parametrize("token", [None, "", "nope", "x" * 129])
    def test_refuses_what_is_not_a_cookie_value(self, service, user, token):
        service.start(user, "", "")

        assert service.find(token) is None

    def test_does_not_find_a_session_idle_for_too_long(self, service, user):
        session, token = service.start(user, "", "")
        age(session, seconds=int(IDLE_TIMEOUT.total_seconds()) + 1)

        assert service.find(token) is None

    def test_does_not_find_a_session_past_its_hard_stop(self, service, user):
        session, token = service.start(user, "", "")
        LoginSession.objects.filter(pk=session.pk).update(
            hard_stop=timezone.now() - timedelta(seconds=1)
        )

        assert service.find(token) is None

    def test_does_not_find_the_session_of_a_switched_off_account(self, service, user):
        _, token = service.start(user, "", "")
        User.objects.filter(pk=user.pk).update(is_active=False)

        assert service.find(token) is None


class TestRecordUse:
    def test_writes_nothing_inside_the_interval(self, service, user):
        session, _ = service.start(user, "10.0.0.1", "A")
        now = session.last_seen + WRITE_INTERVAL - timedelta(seconds=1)

        max_age = service.record_use(session, "10.0.0.2", "B", now=now)

        stored = LoginSession.objects.get(pk=session.pk)
        assert (stored.last_seen, stored.ip, stored.user_agent) == (
            session.last_seen,
            "10.0.0.1",
            "A",
        )
        assert max_age is None

    def test_writes_use_address_and_agent_together_after_the_interval(
        self, service, user
    ):
        session, _ = service.start(user, "10.0.0.1", "A")
        now = session.last_seen + WRITE_INTERVAL

        service.record_use(session, "10.0.0.2", "B", now=now)

        stored = LoginSession.objects.get(pk=session.pk)
        assert (stored.last_seen, stored.ip, stored.user_agent) == (
            now,
            "10.0.0.2",
            "B",
        )

    def test_asks_for_a_new_cookie_after_a_day(self, service, user):
        session, _ = service.start(user, "", "")

        soon = service.record_use(
            session,
            "",
            "",
            now=session.cookie_sent + COOKIE_RESEND_INTERVAL - timedelta(seconds=1),
        )
        later = service.record_use(
            session, "", "", now=session.cookie_sent + COOKIE_RESEND_INTERVAL
        )

        assert soon is None
        assert later == int(IDLE_TIMEOUT.total_seconds())


class TestCookieMaxAge:
    def test_is_the_idle_time_far_from_the_hard_stop(self, service, user):
        session, _ = service.start(user, "", "")

        assert cookie_max_age(session) == int(IDLE_TIMEOUT.total_seconds())

    def test_is_the_time_left_near_the_hard_stop(self, service, user):
        session, _ = service.start(user, "", "")
        now = session.hard_stop - timedelta(hours=2)

        assert cookie_max_age(session, now) == 2 * 60 * 60

    def test_is_never_negative(self, service, user):
        session, _ = service.start(user, "", "")

        assert cookie_max_age(session, session.hard_stop + HARD_STOP) == 0


class TestListFor:
    def test_lists_only_that_users_live_sessions_with_their_own_first(
        self, service, user
    ):
        stranger = User.objects.create(username="other@example.com")
        service.start(stranger, "", "")
        old, _ = service.start(user, "", "")
        expired, _ = service.start(user, "", "")
        age(expired, days=9)
        newer, _ = service.start(user, "", "")

        rows = list(service.list_for(user, own=old))

        assert [row.pk for row in rows] == [old.pk, newer.pk]


class TestClearExpired:
    def test_removes_idle_and_past_hard_stop_rows_and_keeps_live_ones(
        self, service, user
    ):
        live, _ = service.start(user, "", "")
        for _ in range(2):
            idle, _ = service.start(user, "", "")
            age(idle, days=8)
        stopped, _ = service.start(user, "", "")
        LoginSession.objects.filter(pk=stopped.pk).update(
            hard_stop=timezone.now() - timedelta(minutes=1)
        )

        removed = service.clear_expired()

        assert removed == 3
        assert list(LoginSession.objects.values_list("pk", flat=True)) == [live.pk]
