"""A test-only theme that styles the page through contract hooks alone.

It stands in for a custom or community theme: if it renders with every hook
present, a theme written against docs/Themes.md keeps working. It is never
added to THEME_REGISTRY outside a test; tests patch it in with
registry_with_fixture().
"""

from pathlib import Path
from unittest import mock

import smplfrm.themes
from smplfrm.themes.base import Theme

FIXTURE_CSS_PATH = Path(__file__).resolve().parent / "fixture_theme.css"


class ContractFixtureTheme(Theme):
    """Styled by fixture_theme.css, which lives beside this module.

    The stylesheet path is only rendered into the page's <link>; nothing in
    the test suite fetches it, so it does not need to exist under static/.
    """

    def __init__(self):
        super().__init__(
            id="contract-fixture",
            label="Contract fixture",
            description="Test-only theme that uses contract hooks alone",
            stylesheet="css/theme-contract-fixture.css",
        )


def registry_with_fixture():
    """Patch THEME_REGISTRY to the shipped themes plus the fixture theme."""
    return mock.patch.object(
        smplfrm.themes,
        "THEME_REGISTRY",
        [*smplfrm.themes.THEME_REGISTRY, ContractFixtureTheme],
    )
