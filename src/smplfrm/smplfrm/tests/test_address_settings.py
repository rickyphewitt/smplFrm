"""The address people open: the Origin value and the CSRF cookie settings."""

import importlib
import os
from unittest.mock import patch

import pytest

from smplfrm.settings import _configured_origin

SETTINGS = ("SMPL_FRM_PROTOCOL", "SMPL_FRM_HOST", "SMPL_FRM_EXTERNAL_PORT")


@pytest.mark.parametrize(
    "protocol, host, port, expected",
    [
        ("http://", "localhost", 8321, "http://localhost:8321"),
        ("https://", "frame.example.com", 8321, "https://frame.example.com:8321"),
        ("https://", "frame.example.com", 443, "https://frame.example.com"),
        ("http://", "192.168.1.20", 80, "http://192.168.1.20"),
        # A browser keeps the port when it is the other scheme's default.
        ("http://", "frame.example.com", 443, "http://frame.example.com:443"),
        ("https://", "frame.example.com", 80, "https://frame.example.com:80"),
        # A browser sends the host in lower case, so a host set in capitals
        # still matches.
        ("http://", "Frame.Local", 8321, "http://frame.local:8321"),
        ("https://", "FRAME.EXAMPLE.COM", 443, "https://frame.example.com"),
    ],
)
def test_origin_is_the_address_a_browser_shows(protocol, host, port, expected):
    assert _configured_origin(protocol, host, port) == expected


@pytest.fixture
def reload_settings():
    import smplfrm.settings as settings_module

    def reload(**env):
        base = {k: v for k, v in os.environ.items() if k not in SETTINGS}
        with patch.dict(os.environ, {**base, **env}, clear=True):
            return importlib.reload(settings_module)

    yield reload
    importlib.reload(settings_module)


def test_default_address_is_plain_http_on_the_default_port(reload_settings):
    settings = reload_settings()

    assert settings.SMPL_FRM_ORIGIN == "http://localhost:8321"
    assert settings.CSRF_TRUSTED_ORIGINS == ["http://localhost:8321"]
    assert settings.CSRF_COOKIE_NAME == "smplfrm_csrf"
    assert settings.CSRF_COOKIE_SECURE is False
    assert settings.CSRF_COOKIE_HTTPONLY is False
    assert settings.CSRF_COOKIE_SAMESITE == "Lax"


def test_an_https_address_makes_the_csrf_cookie_secure(reload_settings):
    settings = reload_settings(
        SMPL_FRM_PROTOCOL="https://",
        SMPL_FRM_HOST="frame.example.com",
        SMPL_FRM_EXTERNAL_PORT="443",
    )

    assert settings.SMPL_FRM_ORIGIN == "https://frame.example.com"
    assert settings.CSRF_TRUSTED_ORIGINS == ["https://frame.example.com"]
    assert settings.CSRF_COOKIE_SECURE is True


def test_a_host_set_in_capitals_gives_a_lower_case_origin(reload_settings):
    settings = reload_settings(SMPL_FRM_HOST="Frame.Local")

    assert settings.SMPL_FRM_ORIGIN == "http://frame.local:8321"
    assert settings.CSRF_TRUSTED_ORIGINS == ["http://frame.local:8321"]


def test_only_the_configured_address_is_accepted_not_localhost(reload_settings):
    """The check is strict on purpose: localhost is not added to the address."""
    settings = reload_settings(SMPL_FRM_HOST="192.168.1.20")

    assert settings.SMPL_FRM_ORIGIN == "http://192.168.1.20:8321"
    assert settings.CSRF_TRUSTED_ORIGINS == ["http://192.168.1.20:8321"]
