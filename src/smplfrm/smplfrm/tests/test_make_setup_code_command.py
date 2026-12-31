"""The start step that makes the setup code, once per start."""

import io
import re
from pathlib import Path

import pytest
from accounts.models import User
from django.contrib.auth.models import Group
from django.core.management import call_command

from smplfrm.models import SetupCode
from smplfrm.tests.session_client import SessionClient, resource_body

pytestmark = pytest.mark.django_db

CODE_LINE = re.compile(r"^Setup code: ([A-Z2-9]{8})$", re.MULTILINE)


def start():
    """One start of the server. Returns what it printed."""
    out = io.StringIO()
    call_command("make_setup_code", stdout=out)
    return out.getvalue()


def try_code(code):
    client = SessionClient()
    client.fetch_csrf_cookie()
    return client.send(
        "post", "/api/v1/setups", resource_body("setups", {"setup_code": code})
    )


def printed_code(text):
    found = CODE_LINE.findall(text)
    assert len(found) == 1, text
    return found[0]


def test_a_start_prints_exactly_one_code_and_it_works():
    code = printed_code(start())

    assert try_code(code).status_code == 201


def test_a_second_start_makes_a_new_code_and_the_old_one_stops_working():
    first = printed_code(start())
    second = printed_code(start())

    assert first != second
    assert try_code(first).status_code == 403
    assert try_code(second).status_code == 201


def test_the_code_has_eight_characters_that_are_easy_to_read():
    for _ in range(20):
        code = printed_code(start())
        assert not set(code) & set("01OI")


def test_the_database_keeps_only_a_hash():
    code = printed_code(start())

    assert SetupCode.objects.count() == 1
    assert code not in SetupCode.objects.get().code_hash


def test_once_an_administrator_can_log_in_no_code_is_made():
    admin = User.objects.create_user(username="a@example.com", password="x" * 14)
    admin.groups.add(Group.objects.get_or_create(name="admin")[0])

    text = start()

    assert not CODE_LINE.search(text)
    assert not SetupCode.objects.exists()


def test_an_administrator_with_no_password_does_not_stop_the_code():
    admin = User.objects.create_user(username="a@example.com")
    admin.groups.add(Group.objects.get_or_create(name="admin")[0])

    assert CODE_LINE.search(start())


def test_the_start_script_runs_the_step_after_migrate_and_before_gunicorn():
    """Both the web role and the all-in-one role make the code, once."""
    script = (
        Path(__file__).resolve().parents[4] / "docker" / "images" / "entrypoint.sh"
    ).read_text()
    lines = [
        line.strip()
        for line in script.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]

    calls = [i for i, line in enumerate(lines) if line == "make_setup_code"]
    migrates = [i for i, line in enumerate(lines) if "manage.py migrate" in line]
    servers = [i for i, line in enumerate(lines) if "gunicorn smplfrm.wsgi" in line]
    assert len(calls) == 2
    for call, migrate, server in zip(calls, migrates, servers):
        assert migrate < call < server
    # The worker and beat roles never make a code.
    worker = next(i for i, line in enumerate(lines) if line == "worker)")
    end_of_roles = next(i for i, line in enumerate(lines) if line == "esac")
    assert not any(worker < call < end_of_roles for call in calls)


def test_a_start_ends_a_lock_made_by_wrong_codes():
    printed_code(start())
    for _ in range(5):
        assert try_code("WRONGCOD").status_code in {403, 429}
    assert try_code("WRONGCOD").status_code == 429

    code = printed_code(start())

    assert try_code(code).status_code == 201
