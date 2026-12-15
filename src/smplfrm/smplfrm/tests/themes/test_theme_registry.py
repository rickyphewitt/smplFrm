"""Tests for the theme registry.

Mirrors the shape and testing style of smplfrm/tests/plugins/test_plugin_map.py.
"""

from django.contrib.staticfiles import finders
from django.test import TestCase

from smplfrm.themes import (
    DEFAULT_THEME_ID,
    THEME_REGISTRY,
    get_all_themes,
    get_theme_map,
    resolve,
)
from smplfrm.themes.base import Theme
from smplfrm.themes.gallery import GalleryTheme


class TestThemeRegistry(TestCase):
    def test_registry_contains_gallery(self):
        self.assertIn(GalleryTheme, THEME_REGISTRY)

    def test_registry_no_longer_lists_retired_classic(self):
        self.assertNotIn("classic", [cls().id for cls in THEME_REGISTRY])

    def test_default_theme_id_is_gallery(self):
        self.assertEqual(DEFAULT_THEME_ID, "gallery")


class TestGetAllThemes(TestCase):
    def test_returns_registry_declaration_order(self):
        themes = get_all_themes()
        ids = [theme.id for theme in themes]
        expected = [cls().id for cls in THEME_REGISTRY]
        self.assertEqual(ids, expected)

    def test_returns_theme_instances(self):
        themes = get_all_themes()
        for theme in themes:
            self.assertTrue(hasattr(theme, "id"))
            self.assertTrue(hasattr(theme, "label"))
            self.assertTrue(hasattr(theme, "description"))
            self.assertTrue(hasattr(theme, "stylesheet"))
            self.assertTrue(hasattr(theme, "preload_fonts"))


class TestThemePreloadFontsAttribute(TestCase):
    def test_preload_fonts_defaults_to_empty_tuple(self):
        theme = Theme(id="x", label="X", description="d", stylesheet="css/x.css")
        self.assertEqual(theme.preload_fonts, ())

    def test_preload_fonts_is_stored_as_a_tuple(self):
        theme = Theme(
            id="x",
            label="X",
            description="d",
            stylesheet="css/x.css",
            preload_fonts=["fonts/a/a.woff2"],
        )
        self.assertEqual(theme.preload_fonts, ("fonts/a/a.woff2",))

    def test_gallery_preloads_its_two_faces(self):
        self.assertEqual(len(GalleryTheme().preload_fonts), 2)


class TestGetThemeMap(TestCase):
    def test_returns_dict_keyed_by_id(self):
        theme_map = get_theme_map()
        self.assertIn("gallery", theme_map)

    def test_values_are_theme_instances(self):
        theme_map = get_theme_map()
        self.assertIsInstance(theme_map["gallery"], GalleryTheme)


class TestResolve(TestCase):
    def test_resolve_known_id_returns_matching_theme(self):
        theme = resolve("gallery")
        self.assertEqual(theme.id, "gallery")

    def test_resolve_retired_classic_returns_gallery_and_logs_once(self):
        """A config still pinned to the retired Classic theme gets Gallery."""
        with self.assertLogs("smplfrm.themes", level="WARNING") as logs:
            theme = resolve("classic")
        self.assertEqual(theme.id, "gallery")
        self.assertEqual(len(logs.records), 1)
        self.assertIn("'classic'", logs.output[0])

    def test_resolve_unknown_id_returns_default_and_logs(self):
        with self.assertLogs("smplfrm.themes", level="WARNING"):
            theme = resolve("not-a-real-theme")
        self.assertEqual(theme.id, DEFAULT_THEME_ID)

    def test_resolve_empty_string_returns_default_and_logs(self):
        with self.assertLogs("smplfrm.themes", level="WARNING"):
            theme = resolve("")
        self.assertEqual(theme.id, DEFAULT_THEME_ID)

    def test_resolve_none_returns_default_and_logs(self):
        with self.assertLogs("smplfrm.themes", level="WARNING"):
            theme = resolve(None)
        self.assertEqual(theme.id, DEFAULT_THEME_ID)


class TestThemeStylesheets(TestCase):
    """Every registered stylesheet must resolve to a file that exists.

    `resolve()` validates theme ids, not stylesheet paths, so a typo in a
    `Theme.stylesheet` surfaces only as a 404 on the rendered page with the
    frame drawn unstyled and no server-side signal. The path is also what
    `{% static %}` is handed directly in templates/index.html, so it has to
    be resolvable by the staticfiles finders.
    """

    def test_every_registered_stylesheet_exists(self):
        for theme in get_all_themes():
            with self.subTest(theme=theme.id):
                self.assertIsNotNone(
                    finders.find(theme.stylesheet),
                    f"Theme {theme.id!r} declares stylesheet "
                    f"{theme.stylesheet!r}, which no staticfiles finder can "
                    "resolve. Add the file under static/css/ or correct the "
                    "path in the Theme subclass.",
                )
