"""The setup service: the code, its lock and the grants."""

from datetime import timedelta

import pytest
from django.utils import timezone

from smplfrm.models import SetupCode, SetupFailure, SetupGrant
from smplfrm.services.base_service import BaseService
from smplfrm.services.setup_service import (
    CODE_ALPHABET,
    GRANT_LIFETIME,
    GRANT_MAX_CALLS,
    SetupService,
    normalize_code,
    seconds_until,
)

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

    def test_the_right_code_makes_a_grant_each_time(self, service):
        code = service.make_code()

        first = service.redeem(code)
        second = service.redeem(code.lower())

        assert first.external_id != second.external_id
        assert first.cookie_value != second.cookie_value
        assert SetupGrant.objects.count() == 2

    def test_a_wrong_code_makes_nothing_and_is_counted(self, service):
        service.make_code()

        assert service.redeem("WRONGCOD") is None
        assert not SetupGrant.objects.exists()
        assert SetupFailure.objects.count() == 1

    def test_with_no_code_every_try_is_wrong(self, service):
        assert service.redeem("ABCDEFGH") is None


class TestLock:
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

    def test_old_failures_do_not_count(self, service):
        long_ago = timezone.now() - timedelta(minutes=20)
        self.fail(service, 4, long_ago)
        SetupFailure.objects.update(created=long_ago)

        self.fail(service, 4)

        assert service.lock_seconds_left() == 0

    def test_old_rows_are_removed(self, service):
        SetupFailure.objects.create()
        SetupFailure.objects.update(created=timezone.now() - timedelta(hours=2))

        service._record_failure()

        assert SetupFailure.objects.count() == 1


class TestGrant:
    def test_the_cookie_value_is_not_stored_and_the_grant_lasts_thirty_minutes(
        self, service
    ):
        grant = service.create({})

        assert grant.token_hash != grant.cookie_value
        assert grant.expires_at - timezone.now() <= GRANT_LIFETIME
        assert grant.expires_at - timezone.now() > GRANT_LIFETIME - timedelta(seconds=5)

    def test_a_grant_is_found_by_its_cookie_value_until_it_runs_out(self, service):
        grant = service.create({})

        assert service.find_grant(grant.cookie_value).pk == grant.pk
        SetupGrant.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        assert service.find_grant(grant.cookie_value) is None

    @pytest.mark.parametrize("value", [None, "", "x" * 200, "unknown"])
    def test_a_missing_or_made_up_value_finds_nothing(self, service, value):
        service.create({})

        assert service.find_grant(value) is None

    def test_the_public_id_is_not_the_cookie_value(self, service):
        grant = service.create({})

        assert grant.external_id != grant.cookie_value
        assert service.find_grant(grant.external_id) is None

    def test_calls_are_counted_up_to_the_limit(self, service):
        grant = service.create({})

        results = [service.count_call(grant) for _ in range(GRANT_MAX_CALLS + 1)]

        assert results == [True] * GRANT_MAX_CALLS + [False]
        assert SetupGrant.objects.get().calls == GRANT_MAX_CALLS

    def test_making_a_grant_removes_the_ones_that_ran_out(self, service):
        old = service.create({})
        SetupGrant.objects.filter(pk=old.pk).update(
            expires_at=timezone.now() - timedelta(minutes=1)
        )

        service.create({})

        assert SetupGrant.objects.count() == 1

    def test_finish_removes_the_code_and_every_grant(self, service):
        service.make_code()
        service.create({})
        service.create({})

        assert service.finish() is True
        assert not SetupCode.objects.exists()
        assert not SetupGrant.objects.exists()
        assert service.finish() is False

    def test_the_base_methods_read_and_remove_a_grant(self, service):
        grant = service.create({})

        assert service.read(grant.external_id).pk == grant.pk
        assert list(service.list()) == [grant]
        service.delete(grant.external_id)
        assert not SetupGrant.objects.exists()
        service.destroy(grant.external_id)  # a grant that is gone is no error


def test_seconds_until_rounds_up_and_never_goes_below_zero():
    now = timezone.now()

    assert seconds_until(now + timedelta(seconds=1.2), now) == 2
    assert seconds_until(now - timedelta(seconds=5), now) == 0
