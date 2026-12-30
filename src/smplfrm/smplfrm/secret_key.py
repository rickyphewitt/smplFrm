"""The install's own secret key.

Django signs data with SECRET_KEY. A key that every install shares, such as
one written into the source or a sample value in a config file, lets anyone
forge what it signs. So when the operator sets no real key, the install makes
a random one the first time it starts and keeps it in the database folder.
The web, worker and beat processes all read the same file, so they agree. The
folder belongs to the install's volume, so the key is kept across restarts
and travels with a backup of the database.

This module reads the file system only and does not import Django, because
the settings module calls it while Django is still loading.
"""

import logging
import os
import secrets
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# The value shipped in the sample config file. It is public, so it counts as
# no key at all.
SAMPLE_KEY = "change-me"
KEY_FILE_NAME = "secret_key"
# The process that makes the file writes the key a moment after it appears.
# A process that finds the file empty waits up to a second for the key.
_READ_ATTEMPTS = 20
_READ_WAIT_SECONDS = 0.05


def load_secret_key(configured: Optional[str], folder: Path) -> str:
    """The key to use: the configured one, else the one kept in ``folder``.

    ``configured`` is the value of DJANGO_SECRET_KEY. It is used as it is when
    set to anything but empty or the sample value. Otherwise the key file in
    ``folder`` is read, and made first if it does not exist.

    Raises:
        RuntimeError: the key file cannot be read or created. The database
            lives in the same folder, so the install could not run anyway.
    """
    if configured and configured != SAMPLE_KEY:
        return configured
    path = Path(folder) / KEY_FILE_NAME
    try:
        _create(path)
        return _read(path)
    except OSError as e:
        raise RuntimeError(
            f"No DJANGO_SECRET_KEY is set and the key file {path} cannot be "
            "read or created. Make the folder writable or set DJANGO_SECRET_KEY."
        ) from e


def _create(path: Path) -> None:
    """Makes the key file unless it exists.

    The file is created with "exclusive" mode, which fails when it exists, so
    two processes starting together end up with one key: the loser reads what
    the winner wrote.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(secrets.token_urlsafe(64))
    logger.warning(
        "DJANGO_SECRET_KEY is not set: made a secret key for this install and "
        "saved it in %s.",
        path,
    )


def _read(path: Path) -> str:
    """The key in the file. Waits briefly for a process that is still writing it."""
    for _ in range(_READ_ATTEMPTS):
        key = path.read_text(encoding="utf-8").strip()
        if key:
            return key
        time.sleep(_READ_WAIT_SECONDS)
    raise OSError(f"The key file {path} is empty")
