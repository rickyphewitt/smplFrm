"""The session service: making, finding, using and clearing sessions."""

from datetime import timedelta

import pytest
from accounts.models import User
from django.utils import timezone

from smplfrm.models import LoginSession
from smplfrm.services.base_service import BaseService
from smplfrm.services.session_service import (
    IDLE_TIMEOUT,
    MAX_LIVE_SESSIONS,
    SESSION_LIFETIME,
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


def login(service, user, ip="", user_agent="", replacing_token=None):
    """Makes a session; the returned row carries its cookie value."""
    return service.create(
        {
            "user": user,
            "ip": ip,
            "user_agent": user_agent,
            "replacing_token": replacing_token,
        }
    )


def age(session, **how_long):
    """Makes a session look as if it was last used `how_long` ago."""
    LoginSession.objects.filter(pk=session.pk).update(
        last_seen=timezone.now() - timedelta(**how_long)
    )


def test_follows_the_service_pattern(service):
    assert isinstance(service, BaseService)
    assert SessionService.__abstractmethods__ == frozenset()


class TestCreate:
    def test_returns_the_cookie_value_and_stores_only_its_hash(self, service, user):
        session = login(service, user, "10.0.0.1", "Agent")

        token = session.cookie_value
        assert len(token) == 43
        assert session.token_hash == hash_token(token)
        assert token not in {
            *LoginSession.objects.values_list("token_hash", "external_id")[0]
        }
        assert len(session.external_id) == 16

    def test_records_address_and_agent_cut_to_their_limits(self, service, user):
        session = login(service, user, "1" * 60, "a" * 300)

        assert len(session.ip) == 45
        assert len(session.user_agent) == 255

    def test_a_new_session_reads_as_never_used_and_lasts_a_month(self, service, user):
        session = login(service, user)

        assert session.created == session.last_seen
        assert session.expires_at == session.created + SESSION_LIFETIME

    def test_two_sessions_never_share_a_cookie_value(self, service, user):
        first = login(service, user).cookie_value
        second = login(service, user).cookie_value

        assert first != second

    def test_deletes_the_session_it_replaces(self, service, user):
        old = login(service, user).cookie_value

        login(service, user, replacing_token=old)

        assert LoginSession.objects.count() == 1
        assert service.find(old) is None

    def test_a_replaced_session_frees_a_place_at_the_cap(self, service, user):
        tokens = [login(service, user).cookie_value for _ in range(MAX_LIVE_SESSIONS)]

        login(service, user, replacing_token=tokens[-1])

        assert all(service.find(token) for token in tokens[:-1])
        assert LoginSession.objects.count() == MAX_LIVE_SESSIONS

    def test_at_the_cap_the_least_recently_used_session_goes(self, service, user):
        sessions = [login(service, user) for _ in range(MAX_LIVE_SESSIONS)]
        age(sessions[7], hours=5)

        login(service, user)

        assert service.find(sessions[7].cookie_value) is None
        assert LoginSession.objects.count() == MAX_LIVE_SESSIONS

    def test_ended_sessions_do_not_count_toward_the_cap(self, service, user):
        for _ in range(MAX_LIVE_SESSIONS):
            age(login(service, user), days=8)

        login(service, user)

        assert LoginSession.objects.count() == MAX_LIVE_SESSIONS + 1


class TestReadListUpdate:
    def test_read_finds_a_session_by_its_public_id(self, service, user):
        session = login(service, user)

        assert service.read(session.external_id).pk == session.pk

    def test_read_of_an_unknown_id_raises(self, service):
        with pytest.raises(LoginSession.DoesNotExist):
            service.read("doesnotexist1234")

    def test_list_holds_live_sessions_only(self, service, user):
        live = login(service, user)
        age(login(service, user), days=9)

        assert [row.pk for row in service.list(user=user)] == [live.pk]

    def test_update_saves_the_row(self, service, user):
        session = login(service, user)
        session.ip = "10.9.9.9"

        service.update(session)

        assert LoginSession.objects.get(pk=session.pk).ip == "10.9.9.9"


class TestDeleteAndDestroy:
    @pytest.mark.parametrize("method", ["delete", "destroy"])
    def test_both_remove_the_row_so_the_cookie_stops_working(
        self, service, user, method
    ):
        session = login(service, user)

        getattr(service, method)(session.external_id)

        assert not LoginSession.objects.filter(pk=session.pk).exists()
        assert service.find(session.cookie_value) is None

    def test_leaves_the_users_other_sessions(self, service, user):
        first = login(service, user)
        other = login(service, user)

        service.delete(first.external_id)

        assert service.find(other.cookie_value) is not None

    def test_an_unknown_id_is_ignored(self, service, user):
        login(service, user)

        service.delete("doesnotexist1234")

        assert LoginSession.objects.count() == 1


class TestFind:
    def test_finds_a_live_session_with_its_user(self, service, user):
        session = login(service, user)

        found = service.find(session.cookie_value)

        assert found.pk == session.pk
        assert found.user == user

    @pytest.mark.parametrize("token", [None, "", "nope", "x" * 129])
    def test_refuses_what_is_not_a_cookie_value(self, service, user, token):
        login(service, user)

        assert service.find(token) is None

    def test_does_not_find_a_session_idle_for_too_long(self, service, user):
        session = login(service, user)
        age(session, seconds=int(IDLE_TIMEOUT.total_seconds()) + 1)

        assert service.find(session.cookie_value) is None

    def test_does_not_find_a_session_past_its_end(self, service, user):
        session = login(service, user)
        LoginSession.objects.filter(pk=session.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )

        assert service.find(session.cookie_value) is None

    def test_does_not_find_the_session_of_a_switched_off_account(self, service, user):
        session = login(service, user)
        User.objects.filter(pk=user.pk).update(is_active=False)

        assert service.find(session.cookie_value) is None

    def test_does_not_find_the_session_of_a_deleted_account(self, service, user):
        session = login(service, user)
        User.objects.filter(pk=user.pk).update(deleted=True)

        assert service.find(session.cookie_value) is None


class TestRecordUse:
    def test_writes_nothing_inside_the_interval(self, service, user):
        session = login(service, user, "10.0.0.1", "A")
        now = session.last_seen + WRITE_INTERVAL - timedelta(seconds=1)

        service.record_use(session, "10.0.0.2", "B", now=now)

        stored = LoginSession.objects.get(pk=session.pk)
        assert (stored.last_seen, stored.ip, stored.user_agent) == (
            session.last_seen,
            "10.0.0.1",
            "A",
        )

    def test_writes_use_address_and_agent_together_after_the_interval(
        self, service, user
    ):
        session = login(service, user, "10.0.0.1", "A")
        now = session.last_seen + WRITE_INTERVAL

        service.record_use(session, "10.0.0.2", "B", now=now)

        stored = LoginSession.objects.get(pk=session.pk)
        assert (stored.last_seen, stored.ip, stored.user_agent) == (
            now,
            "10.0.0.2",
            "B",
        )

    def test_never_moves_the_end_of_the_session(self, service, user):
        session = login(service, user)
        ends = session.expires_at

        service.record_use(session, "", "", now=session.last_seen + timedelta(days=5))

        assert LoginSession.objects.get(pk=session.pk).expires_at == ends


class TestCookieMaxAge:
    def test_at_login_it_runs_to_the_end_of_the_session(self, service, user):
        session = login(service, user)

        assert cookie_max_age(session, session.created) == int(
            SESSION_LIFETIME.total_seconds()
        )

    def test_is_the_time_left_later(self, service, user):
        session = login(service, user)
        now = session.expires_at - timedelta(hours=2)

        assert cookie_max_age(session, now) == 2 * 60 * 60

    def test_is_never_negative(self, service, user):
        session = login(service, user)

        assert cookie_max_age(session, session.expires_at + SESSION_LIFETIME) == 0


class TestListFor:
    def test_lists_only_that_users_live_sessions_with_their_own_first(
        self, service, user
    ):
        stranger = User.objects.create(username="other@example.com")
        login(service, stranger)
        old = login(service, user)
        age(login(service, user), days=9)
        newer = login(service, user)

        rows = list(service.list_for(user, own=old))

        assert [row.pk for row in rows] == [old.pk, newer.pk]


class TestClearExpired:
    def test_removes_idle_and_past_end_rows_and_keeps_live_ones(self, service, user):
        live = login(service, user)
        for _ in range(2):
            age(login(service, user), days=8)
        stopped = login(service, user)
        LoginSession.objects.filter(pk=stopped.pk).update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )

        removed = service.clear_expired()

        assert removed == 3
        assert list(LoginSession.objects.values_list("pk", flat=True)) == [live.pk]


class TestEndOthersAndRenewCookie:
    def make(self, user):
        return SessionService().create(
            {"user": user, "ip": "10.0.0.1", "user_agent": "x"}
        )

    def test_every_session_but_the_one_kept_ends(self, email_user):
        keep, other, third = (self.make(email_user) for _ in range(3))
        stranger = self.make(User.objects.create_user(username="two@example.com"))

        ended = SessionService.end_others(email_user, keep=keep)

        assert ended == 2
        assert set(LoginSession.objects.values_list("pk", flat=True)) == {
            keep.pk,
            stranger.pk,
        }
        assert other.pk and third.pk

    def test_with_nothing_kept_every_session_of_the_user_ends(self, email_user):
        self.make(email_user)
        self.make(email_user)

        assert SessionService.end_others(email_user) == 2

    def test_a_new_cookie_value_keeps_the_id_and_the_end_time(self, email_user):
        session = self.make(email_user)
        old = session.cookie_value
        service = SessionService()

        new = service.renew_cookie(session)

        assert new != old
        assert service.find(old) is None
        found = service.find(new)
        assert found.external_id == session.external_id
        assert found.expires_at == session.expires_at
