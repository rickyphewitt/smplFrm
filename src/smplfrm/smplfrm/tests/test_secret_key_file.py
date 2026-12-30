"""The install's own secret key, kept in the database folder."""

import os
import stat
import threading

import pytest

from smplfrm import secret_key
from smplfrm.secret_key import KEY_FILE_NAME, SAMPLE_KEY, load_secret_key


def test_a_configured_key_is_used_and_no_file_is_made(tmp_path):
    assert load_secret_key("my-production-key", tmp_path) == "my-production-key"
    assert not (tmp_path / KEY_FILE_NAME).exists()


@pytest.mark.parametrize("configured", [None, "", SAMPLE_KEY])
def test_no_real_key_makes_a_file_and_uses_it(tmp_path, configured):
    key = load_secret_key(configured, tmp_path)

    assert len(key) >= 64
    assert (tmp_path / KEY_FILE_NAME).read_text() == key
    assert key != SAMPLE_KEY


def test_a_second_start_reuses_the_key(tmp_path):
    first = load_secret_key(None, tmp_path)

    assert load_secret_key(None, tmp_path) == first
    assert load_secret_key(SAMPLE_KEY, tmp_path) == first


def test_two_installs_get_two_keys(tmp_path):
    one, two = tmp_path / "one", tmp_path / "two"

    assert load_secret_key(None, one) != load_secret_key(None, two)


def test_the_file_is_readable_by_its_owner_only(tmp_path):
    load_secret_key(None, tmp_path)

    mode = stat.S_IMODE(os.stat(tmp_path / KEY_FILE_NAME).st_mode)
    assert mode == 0o600


def test_the_folder_is_made_when_missing(tmp_path):
    folder = tmp_path / "db"

    load_secret_key(None, folder)

    assert (folder / KEY_FILE_NAME).is_file()


def test_processes_starting_together_all_end_up_with_one_key(tmp_path):
    keys = []

    def start():
        keys.append(load_secret_key(None, tmp_path))

    threads = [threading.Thread(target=start) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(set(keys)) == 1


def test_the_making_of_the_key_is_logged_once(tmp_path, caplog):
    with caplog.at_level("WARNING", logger="smplfrm.secret_key"):
        load_secret_key(None, tmp_path)
        load_secret_key(None, tmp_path)

    assert len([r for r in caplog.records if "made a secret key" in r.message]) == 1
    assert load_secret_key(None, tmp_path) not in caplog.text


def test_a_folder_that_cannot_be_written_says_so(tmp_path):
    blocker = tmp_path / "db"
    blocker.write_text("a file, not a folder")

    with pytest.raises(RuntimeError, match="DJANGO_SECRET_KEY"):
        load_secret_key(None, blocker)


def test_an_empty_file_is_an_error_not_an_empty_key(tmp_path, monkeypatch):
    monkeypatch.setattr(secret_key, "_READ_WAIT_SECONDS", 0)
    (tmp_path / KEY_FILE_NAME).write_text("")

    with pytest.raises(RuntimeError, match="DJANGO_SECRET_KEY"):
        load_secret_key(None, tmp_path)
