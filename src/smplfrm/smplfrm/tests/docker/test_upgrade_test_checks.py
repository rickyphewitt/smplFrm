"""Value checks and helpers in scripts/upgrade_test.py.

After an upgrade only the values the test seeded are compared, so a field
the new image adds or fills in does not fail it. Docker failure messages
must not show the Redis password, and image pulls are tried again.
"""

import runpy
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[5]
SCRIPT = runpy.run_path(str(REPO_ROOT / "scripts" / "upgrade_test.py"))
CUSTOM_CONFIG = SCRIPT["CUSTOM_CONFIG"]
WEATHER_SETTINGS = SCRIPT["WEATHER_SETTINGS"]
config_problems = SCRIPT["config_problems"]
settings_problems = SCRIPT["settings_problems"]
expected_preset_theme = SCRIPT["expected_preset_theme"]
redact = SCRIPT["redact"]
pull = SCRIPT["pull"]
UpgradeTest = SCRIPT["UpgradeTest"]
UpgradeFailed = SCRIPT["UpgradeFailed"]


def test_extra_config_fields_are_ignored():
    got = dict(CUSTOM_CONFIG, theme="classic", frame="none", name="x")

    problems, _ = config_problems(
        dict(CUSTOM_CONFIG, theme="classic"), got, {"classic", "gallery"}
    )

    assert problems == []


def test_changed_seeded_value_is_reported():
    got = dict(CUSTOM_CONFIG, timezone="UTC")

    problems, _ = config_problems(dict(CUSTOM_CONFIG), got, {"gallery"})

    assert problems == ["config timezone is 'UTC', want 'Europe/Berlin'"]


def test_retired_theme_is_judged_by_the_listed_themes():
    got = dict(CUSTOM_CONFIG, theme="gallery")

    problems, notes = config_problems(
        dict(CUSTOM_CONFIG, theme="classic"), got, {"gallery"}
    )

    assert problems == []
    assert "not listed" in notes[0]


def test_new_plugin_setting_keys_are_ignored():
    got = dict(WEATHER_SETTINGS, refresh_minutes=30)

    assert settings_problems(WEATHER_SETTINGS, got) == []
    assert settings_problems(WEATHER_SETTINGS, dict(got, temp_unit="F")) == [
        "weather setting temp_unit is 'F', want 'C'"
    ]


@pytest.mark.parametrize(
    "listed", [{"classic", "gallery"}, {"gallery"}], ids=["classic-listed", "retired"]
)
def test_active_preset_ends_on_gallery(listed):
    theme, _ = expected_preset_theme(listed)

    assert theme == "gallery"


def test_active_preset_fails_when_gallery_is_not_listed():
    theme, reason = expected_preset_theme({"classic"})

    assert theme is None
    assert "gallery" in reason


def test_redis_password_is_hidden():
    args = ["run", "-e", "REDIS_PASSWORD=abc123", "redis", "--requirepass", "abc123"]

    text = redact(args)

    assert "abc123" not in text
    assert text == "run -e REDIS_PASSWORD=*** redis --requirepass ***"


def test_pull_tries_again_then_gives_up(monkeypatch):
    calls, waits = [], []

    def failing_docker(*args, check=True):
        calls.append(args)
        raise UpgradeFailed("rate limited")

    monkeypatch.setitem(pull.__globals__, "docker", failing_docker)

    with pytest.raises(UpgradeFailed):
        pull("redis@sha256:abc", tries=3, backoff=5, sleep=waits.append)

    assert len(calls) == 3
    assert waits == [5, 10]


@pytest.mark.parametrize("role", [None, "web", "worker", "beat"])
def test_app_containers_cannot_reach_the_weather_api(monkeypatch, role):
    calls = []
    test = UpgradeTest("v0.7.0", "smplfrm-local:latest", False, "t", 1)
    monkeypatch.setitem(
        UpgradeTest.run_app.__globals__,
        "docker",
        lambda *args, check=True: calls.append(args) or "",
    )

    test.run_app("t-app", "smplfrm-local:latest", role=role, publish=False)

    args = calls[0]
    flag = args.index("--add-host")
    assert args[flag + 1] == "api.open-meteo.com:127.0.0.1"
    # After the image, Docker would pass the flag to the container command.
    assert flag < args.index("smplfrm-local:latest")


def _config(config_id, name):
    return {"id": config_id, "attributes": {"name": name}}


def test_renamed_preset_with_the_same_id_passes():
    configs = {"p1": _config("p1", "smplFrm"), "c1": _config("c1", "custom-1")}

    assert SCRIPT["preset_name_problems"](configs, "p1") == []


def test_preset_that_kept_the_old_name_is_reported():
    configs = {"p1": _config("p1", "smplFrm Default")}

    problems = SCRIPT["preset_name_problems"](configs, "p1")

    assert "is named 'smplFrm Default', want 'smplFrm'" in problems[0]
    assert "still have the name 'smplFrm Default'" in problems[1]


def test_missing_preset_and_leftover_old_name_are_reported():
    configs = {"p2": _config("p2", "smplFrm Default"), "p3": _config("p3", "smplFrm")}

    problems = SCRIPT["preset_name_problems"](configs, "p1")

    assert problems == [
        "built-in preset p1 is gone",
        "configs ['p2'] still have the name 'smplFrm Default'",
    ]
