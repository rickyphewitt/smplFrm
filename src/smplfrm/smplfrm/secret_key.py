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
import tempfile
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# The value shipped in the sample config file. It is public, so it counts as
# no key at all.
SAMPLE_KEY = "change-me"
KEY_FILE_NAME = "secret_key"


def load_secret_key(configured: Optional[str], folder: Path) -> str:
    """The key to use: the configured one, else the one kept in ``folder``.

    ``configured`` is the value of DJANGO_SECRET_KEY. It is used as it is when
    set to anything but empty or the sample value. Otherwise the key file in
    ``folder`` is read, and made first if it does not exist.

    Raises:
        RuntimeError: the key file cannot be read or created, or it is empty.
            The database lives in the same folder, so an unwritable folder
            would stop the install anyway.
    """
    if configured and configured != SAMPLE_KEY:
        return configured
    path = Path(folder) / KEY_FILE_NAME
    try:
        _create(path)
        key = path.read_text(encoding="utf-8").strip()
    except OSError as e:
        raise RuntimeError(
            f"No DJANGO_SECRET_KEY is set and the key file {path} cannot be "
            "read or created. Make the folder writable or set DJANGO_SECRET_KEY."
        ) from e
    if not key:
        raise RuntimeError(
            f"The key file {path} is empty. Delete it so a new key is made, or "
            "set DJANGO_SECRET_KEY."
        )
    return key


def _create(path: Path) -> None:
    """Makes the key file unless it exists.

    The key is written in full to a temporary file in the same folder and then
    linked to its final name. A link fails when the name is taken, so two
    processes starting together end up with one key (the loser reads the
    winner's), and a reader never sees a half-written or empty file, even if a
    process dies half way.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(secrets.token_urlsafe(64))
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            return
        logger.warning(
            "DJANGO_SECRET_KEY is not set: made a secret key for this install "
            "and saved it in %s.",
            path,
        )
    finally:
        os.unlink(temporary)
