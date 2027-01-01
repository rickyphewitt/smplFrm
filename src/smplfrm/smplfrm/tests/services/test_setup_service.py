"""The setup service: the code, its lock, the signed cookie and the call count."""

from datetime import timedelta
from unittest import mock

import pytest
from django.core import signing
from django.utils import timezone

from smplfrm.models import SetupCode
from smplfrm.services.base_service import BaseService
from smplfrm.services.setup_service import (
    CODE_ALPHABET,
    COOKIE_LIFETIME,
    SETUP_MAX_CALLS,
    SetupService,
    SetupStale,
    normalize_code,
    seconds_until,
)
from smplfrm.services.user_service import UserService

pytestmark = pytest.mark.django_db


@pytest.fixture
def service():
    return SetupService()


def test_follows_the_service_pattern(service):
    assert isinstance(service, BaseService)
    assert SetupService.__abstractmethods__ == frozenset()


class TestCode:
    def test_it_has_eight_characters_from_the_alphabet(self, service):
        code = service.make_code()

        assert len(code) == 8
        assert set(code) <= set(CODE_ALPHABET)

    def test_codes_are_not_repeated(self, service):
        assert len({service.make_code() for _ in range(50)}) == 50

    def test_there_is_one_stored_code_and_it_is_a_hash(self, service):
        service.make_code()
        code = service.make_code()

        assert SetupCode.objects.count() == 1
        assert code not in SetupCode.objects.get().code_hash

    def test_the_row_carries_the_code_once_and_does_not_store_it(self, service):
        row = service.create({})

        assert len(row.plain_code) == 8
        assert row.plain_code not in str(list(SetupCode.objects.values()))
        assert len(row.external_id) == 16

    @pytest.mark.parametrize(
        "typed, normal",
        [
            ("abcd-efgh", "ABCDEFGH"),
            (" ab cd  ef-gh ", "ABCDEFGH"),
            ("K7Q4MZ2P", "K7Q4MZ2P"),
        ],
    )
    def test_case_spaces_and_dashes_are_dropped(self, typed, normal):
        assert normalize_code(typed) == normal

    def test_the_right_code_names_the_setup_each_time(self, service):
        code = service.make_code()

        first = service.redeem(code)
        second = service.redeem(code.lower())

        assert first.pk == second.pk
        assert SetupCode.objects.count() == 1

    def test_a_wrong_code_gives_nothing_and_is_counted(self, service):
        service.make_code()

        assert service.redeem("WRONGCOD") is None
        assert SetupCode.objects.get().failed_count == 1

    def test_with_no_code_every_try_is_wrong_and_nothing_is_counted(self, service):
        assert service.redeem("ABCDEFGH") is None
        assert not SetupCode.objects.exists()


class TestStartClearsTheLock:
    def test_making_a_code_forgets_the_wrong_codes_and_the_lock(self, service):
        service.make_code()
        for _ in range(5):
            service._record_failure()
        assert service.lock_seconds_left() > 0

        service.make_code()

        row = SetupCode.objects.get()
        assert service.lock_seconds_left() == 0
        assert (row.failed_count, row.window_started, row.locked_until) == (
            0,
            None,
            None,
        )


class TestLock:
    @pytest.fixture(autouse=True)
    def _code(self, service):
        service.make_code()

    def fail(self, service, times, now=None):
        for _ in range(times):
            service._record_failure(now)

    def test_four_failures_do_not_lock(self, service):
        self.fail(service, 4)

        assert service.lock_seconds_left() == 0

    def test_the_fifth_locks_for_fifteen_minutes_from_itself(self, service):
        now = timezone.now()
        self.fail(service, 5, now)

        assert service.lock_seconds_left(now) == 900
        assert service.lock_seconds_left(now + timedelta(seconds=300)) == 600
        assert service.lock_seconds_left(now + timedelta(minutes=15)) == 0

    def test_the_window_runs_from_the_first_wrong_code(self, service):
        start = timezone.now()
        for minutes in [0, 6, 12, 14, 14.5]:
            service._record_failure(start + timedelta(minutes=minutes))

        assert service.lock_seconds_left(start + timedelta(minutes=14.6)) > 0
        # Counted from the fifth wrong code, not from the first.
        assert (
            service.lock_seconds_left(start + timedelta(minutes=14.5, seconds=1)) > 800
        )

    def test_wrong_codes_spread_over_more_than_the_window_do_not_lock(self, service):
        start = timezone.now()
        for minutes in [0, 8, 16, 17, 18]:
            service._record_failure(start + timedelta(minutes=minutes))

        assert service.lock_seconds_left(start + timedelta(minutes=19)) == 0
        assert SetupCode.objects.get().failed_count == 3

    def test_after_a_lock_the_next_wrong_code_counts_from_none(self, service):
        start = timezone.now()
        self.fail(service, 5, start)
        later = start + timedelta(minutes=16)

        service._record_failure(later)

        row = SetupCode.objects.get()
        assert row.failed_count == 1
        assert service.lock_seconds_left(later) == 0

    def test_the_count_is_raised_by_the_database_so_workers_agree(self, service):
        self.fail(service, 3)
        stale = SetupCode.objects.get()  # another worker's copy of the row

        service._record_failure()

        assert stale.failed_count == 3
        assert SetupCode.objects.get().failed_count == 4

    def test_the_lock_is_not_started_twice(self, service):
        start = timezone.now()
        self.fail(service, 5, start)
        first_end = SetupCode.objects.get().locked_until

        service._record_failure(start + timedelta(minutes=1))

        assert SetupCode.objects.get().locked_until == first_end


class TestCookie:
    def test_it_names_the_setup_and_is_found_again(self, service):
        setup = service.create({})

        value = service.sign_cookie(setup)

        assert value.startswith(setup.external_id + ":")
        assert service.find_setup(value).pk == setup.pk

    @pytest.mark.parametrize("value", [None, "", "x" * 300, "unknown", "a:b:c"])
    def test_a_missing_or_made_up_value_finds_nothing(self, service, value):
        service.create({})

        assert service.find_setup(value) is None

    def test_the_bare_public_id_is_not_a_cookie(self, service):
        setup = service.create({})

        assert service.find_setup(setup.external_id) is None

    def test_a_value_signed_with_another_key_is_refused(self, service):
        setup = service.create({})
        forged = signing.TimestampSigner(key="other", salt="smplfrm.setup").sign(
            setup.external_id
        )

        assert service.find_setup(forged) is None

    def test_a_value_signed_for_another_purpose_is_refused(self, service):
        setup = service.create({})
        other = signing.TimestampSigner(salt="something.else").sign(setup.external_id)

        assert service.find_setup(other) is None

    def test_an_altered_id_is_refused(self, service):
        setup = service.create({})
        value = service.sign_cookie(setup)

        assert service.find_setup("Abcdefgh12345678" + value[16:]) is None

    def test_it_stops_working_after_its_lifetime_and_not_before(self, service):
        setup = service.create({})
        value = service.sign_cookie(setup)
        now = timezone.now().timestamp()

        with mock.patch(
            "time.time", return_value=now + COOKIE_LIFETIME.total_seconds() - 5
        ):
            assert service.find_setup(value) is not None
        with mock.patch(
            "time.time", return_value=now + COOKIE_LIFETIME.total_seconds() + 5
        ):
            assert service.find_setup(value) is None

    def test_the_signed_id_is_read_without_asking_whether_the_setup_exists(
        self, service
    ):
        setup = service.create({})
        value = service.sign_cookie(setup)
        assert service.signed_setup_id(value) == setup.external_id

        service.finish()

        assert service.signed_setup_id(value) == setup.external_id
        assert service.find_setup(value) is None

    def test_a_cookie_of_a_replaced_setup_still_has_a_signed_id(self, service):
        first = service.create({})
        value = service.sign_cookie(first)

        service.create({})

        assert service.signed_setup_id(value) == first.external_id

    @pytest.mark.parametrize("value", [None, "", "x" * 300, "unknown", "a:b:c"])
    def test_no_signed_id_in_a_missing_or_made_up_value(self, service, value):
        assert service.signed_setup_id(value) is None

    def test_no_signed_id_in_a_value_of_another_key_an_altered_or_an_old_one(
        self, service
    ):
        setup = service.create({})
        value = service.sign_cookie(setup)
        forged = signing.TimestampSigner(key="other", salt="smplfrm.setup").sign(
            setup.external_id
        )
        now = timezone.now().timestamp()

        assert service.signed_setup_id(forged) is None
        assert service.signed_setup_id("Abcdefgh12345678" + value[16:]) is None
        with mock.patch(
            "time.time", return_value=now + COOKIE_LIFETIME.total_seconds() + 5
        ):
            assert service.signed_setup_id(value) is None

    def test_a_new_start_ends_every_cookie(self, service):
        value = service.sign_cookie(service.create({}))

        service.create({})

        assert service.find_setup(value) is None

    def test_finishing_setup_ends_every_cookie(self, service):
        value = service.sign_cookie(service.create({}))

        assert service.finish() is True

        assert service.find_setup(value) is None
        assert service.finish() is False


class TestCalls:
    def test_calls_are_counted_up_to_the_limit(self, service):
        setup = service.create({})

        results = [service.count_call(setup) for _ in range(SETUP_MAX_CALLS + 1)]

        assert results == [True] * SETUP_MAX_CALLS + [False]
        assert SetupCode.objects.get().calls == SETUP_MAX_CALLS

    def test_the_right_code_starts_the_count_over(self, service):
        setup = service.create({})
        for _ in range(SETUP_MAX_CALLS):
            service.count_call(setup)
        assert service.count_call(setup) is False

        again = service.redeem(setup.plain_code)

        assert again.calls == 0
        assert SetupCode.objects.get().calls == 0
        assert service.count_call(again) is True

    def test_a_wrong_code_does_not_start_the_count_over(self, service):
        setup = service.create({})
        for _ in range(SETUP_MAX_CALLS):
            service.count_call(setup)

        assert service.redeem("WRONGCOD") is None

        assert SetupCode.objects.get().calls == SETUP_MAX_CALLS

    def test_the_right_code_leaves_the_wrong_code_count_and_lock_alone(self, service):
        setup = service.create({})
        for _ in range(3):
            service.redeem("WRONGCOD")
        before = SetupCode.objects.values(
            "failed_count", "window_started", "locked_until"
        ).get()
        assert before["failed_count"] == 3

        assert service.redeem(setup.plain_code) is not None

        after = SetupCode.objects.values(
            "failed_count", "window_started", "locked_until"
        ).get()
        assert after == before


class TestBaseMethods:
    def test_the_row_is_read_listed_and_removed(self, service):
        setup = service.create({})

        assert service.read(setup.external_id).pk == setup.pk
        assert list(service.list()) == [setup]
        service.delete(setup.external_id)
        assert not SetupCode.objects.exists()
        service.destroy(setup.external_id)  # a setup that is gone is no error

    def test_the_update_saves_the_row(self, service):
        setup = service.create({})
        setup.calls = 3

        service.update(setup)

        assert SetupCode.objects.get().calls == 3


class TestBindAndComplete:
    NEW = "a brand new passphrase here"

    def made_user(self, service, name="a@example.com"):
        setup = SetupCode.objects.first() or service.create({})
        user = UserService().create_first_admin(name, setup)
        setup.refresh_from_db()
        return setup, user

    def test_binding_ties_the_setup_to_the_account(self, service):
        setup = service.create({})
        user = UserService().create({"username": "a@example.com"})

        service.bind_user(setup, user)

        setup.refresh_from_db()
        assert setup.pending_user_id == user.pk

    def test_binding_another_account_replaces_the_first(self, service):
        setup, first = self.made_user(service)
        second = UserService().create({"username": "b@example.com"})

        service.bind_user(setup, second)

        setup.refresh_from_db()
        assert setup.pending_user_id == second.pk

    def test_completing_sets_the_password_and_closes_setup(self, service):
        setup, user = self.made_user(service)

        done = service.complete(setup, self.NEW)

        assert done.pk == user.pk
        user.refresh_from_db()
        assert user.check_password(self.NEW)
        assert not SetupCode.objects.exists()

    def test_completing_approves_a_pending_frame_and_leaves_a_blocked_one(
        self, service
    ):
        from smplfrm.models import FrameState
        from smplfrm.services.frame_service import FrameService

        pending, _ = FrameService().register("Browser", "10.0.0.1")
        blocked, _ = FrameService().register("Browser", "10.0.0.2")
        FrameState.objects.create(frame=blocked, state=FrameState.STATE_BLOCKED)
        setup, _ = self.made_user(service)
        service.complete(setup, self.NEW, pending)
        setup, _ = self.made_user(service, "b@example.com")
        service.complete(setup, self.NEW + "2", blocked)

        newest = lambda frame: (  # noqa: E731
            FrameState.objects.filter(frame=frame).newest_first().first().state
        )
        assert newest(pending) == FrameState.STATE_ACTIVE
        assert newest(blocked) == FrameState.STATE_BLOCKED

    def test_a_weak_password_is_refused_before_anything_changes(self, service):
        from smplfrm.jsonapi.exceptions import PasswordInvalidError

        setup, user = self.made_user(service)

        with pytest.raises(PasswordInvalidError):
            service.complete(setup, "short")

        assert SetupCode.objects.exists()
        user.refresh_from_db()
        assert not user.has_usable_password()

    def test_a_setup_whose_account_was_replaced_is_refused(self, service):
        setup, user = self.made_user(service)
        user.delete()
        setup.refresh_from_db()

        with pytest.raises(SetupStale):
            service.complete(setup, self.NEW)

    def test_a_setup_that_already_finished_is_refused(self, service):
        setup, _ = self.made_user(service)
        stale_copy = SetupCode.objects.get(pk=setup.pk)
        service.complete(setup, self.NEW)

        with pytest.raises(SetupStale):
            service.complete(stale_copy, self.NEW + "2")


def test_seconds_until_rounds_up_and_never_goes_below_zero():
    now = timezone.now()

    assert seconds_until(now + timedelta(seconds=1.2), now) == 2
    assert seconds_until(now - timedelta(seconds=5), now) == 0
