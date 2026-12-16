"""Theme check in scripts/upgrade_test.py.

The upgrade test seeds a theme on the old release. The expected theme after
the upgrade depends on the new image: kept while the new image still lists
that theme, the default theme once it has been retired.
"""

import runpy
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]
SCRIPT = runpy.run_path(str(REPO_ROOT / "scripts" / "upgrade_test.py"))
expected_theme = SCRIPT["expected_theme"]


def test_listed_theme_is_kept():
    theme, reason = expected_theme("classic", {"classic", "gallery"})

    assert theme == "classic"
    assert "still listed" in reason


def test_retired_theme_becomes_gallery():
    theme, reason = expected_theme("classic", {"gallery"})

    assert theme == "gallery"
    assert "not listed" in reason
