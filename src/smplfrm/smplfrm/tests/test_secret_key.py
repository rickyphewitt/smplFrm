"""Tests for reading SECRET_KEY from the DJANGO_SECRET_KEY environment variable."""

import importlib
import os
from unittest.mock import patch

DEV_FALLBACK = "django-insecure-1s5!+gf*u0x34#3+@1w%=np!^1o_ee$@$!_j2c!uh!aidkr3ja"


def _reload_settings():
    """Reload the settings module so patched env vars take effect."""
    import smplfrm.settings as settings_module

    return importlib.reload(settings_module)


class TestSecretKeyFromEnv:
    """SECRET_KEY should be read from DJANGO_SECRET_KEY env var."""

    def test_uses_env_var_when_set(self):
        """When DJANGO_SECRET_KEY is set, SECRET_KEY uses that value."""
        with patch.dict(os.environ, {"DJANGO_SECRET_KEY": "my-production-key"}):
            settings = _reload_settings()
            assert settings.SECRET_KEY == "my-production-key"

    def test_uses_the_installs_own_key_when_unset(self):
        """When DJANGO_SECRET_KEY is not set, SECRET_KEY is the key kept in the
        database folder, never the key that used to ship in the source.

        Changed from a test that expected the shipped development key: every
        install then shared one public key, so the key is now made per install
        (see test_secret_key_file.py for how it is made and kept).
        """
        env_without = {k: v for k, v in os.environ.items() if k != "DJANGO_SECRET_KEY"}
        with patch.dict(os.environ, env_without, clear=True):
            settings = _reload_settings()
            key_file = settings.BASE_DIR / settings.SMPL_FRM_DB_FOLDER / "secret_key"
            assert settings.SECRET_KEY != DEV_FALLBACK
            assert settings.SECRET_KEY == key_file.read_text().strip()

    def test_the_sample_value_counts_as_no_key(self):
        """The sample config file ships DJANGO_SECRET_KEY=change-me."""
        with patch.dict(os.environ, {"DJANGO_SECRET_KEY": "change-me"}):
            settings = _reload_settings()
            assert settings.SECRET_KEY != "change-me"
            assert settings.SECRET_KEY != DEV_FALLBACK
