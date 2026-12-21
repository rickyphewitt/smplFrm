import json
from html.parser import HTMLParser
from unittest.mock import patch

from django.test import TestCase, override_settings

import smplfrm.themes as themes
from smplfrm.models import Config
from smplfrm.themes.base import Theme
from smplfrm.themes.gallery import GalleryTheme


class _PreloadingTheme(Theme):
    def __init__(self):
        super().__init__(
            id="preloading",
            label="Preloading",
            description="Declares two preload fonts",
            stylesheet="css/base.css",
            preload_fonts=(
                "fonts/geist/geist-latin-400-normal.woff2",
                "fonts/geist/geist-latin-500-normal.woff2",
            ),
        )


class _NoPreloadTheme(Theme):
    def __init__(self):
        super().__init__(
            id="no-preload",
            label="No preload",
            description="Declares no preload fonts",
            stylesheet="css/base.css",
        )


class TestIndexViewVersionContext(TestCase):
    """Tests that IndexView passes version from VersionService to template context."""

    def setUp(self):
        """Ensure an active config exists so IndexView renders without error."""
        Config.objects.all().delete()
        Config.objects.create(
            name="smplFrm",
            is_active=True,
            display_date=True,
            display_clock=True,
            image_refresh_interval=30000,
            image_transition_type="fade",
        )

    @patch("smplfrm.services.version_service.VersionService.get_version")
    def test_version_key_present_in_context(self, mock_get_version):
        """Template context includes the 'version' key."""
        mock_get_version.return_value = "v1.0.0"
        response = self.client.get("/")
        self.assertIn("version", response.context)

    @patch("smplfrm.services.version_service.VersionService.get_version")
    def test_version_value_comes_from_version_service(self, mock_get_version):
        """The version context value is the return value of VersionService.get_version()."""
        mock_get_version.return_value = "test-sentinel"
        response = self.client.get("/")
        self.assertEqual(response.context["version"], "test-sentinel")
        mock_get_version.assert_called_once()

    @patch("smplfrm.services.version_service.VersionService.get_version")
    def test_version_with_tag(self, mock_get_version):
        """When VersionService returns a tag version, context reflects it."""
        mock_get_version.return_value = "v2.3.1"
        response = self.client.get("/")
        self.assertEqual(response.context["version"], "v2.3.1")

    @patch("smplfrm.services.version_service.VersionService.get_version")
    def test_version_with_hash(self, mock_get_version):
        """When VersionService returns a commit hash, context reflects it."""
        mock_get_version.return_value = "abc1234"
        response = self.client.get("/")
        self.assertEqual(response.context["version"], "abc1234")

    @patch("smplfrm.services.version_service.VersionService.get_version")
    def test_version_unknown(self, mock_get_version):
        """When VersionService returns 'unknown', context reflects it."""
        mock_get_version.return_value = "unknown"
        response = self.client.get("/")
        self.assertEqual(response.context["version"], "unknown")


class TestIndexViewVersionTemplateRendering(TestCase):
    """Tests that the About tab renders version with correct links based on version type."""

    def setUp(self):
        """Ensure an active config exists so IndexView renders without error."""
        Config.objects.all().delete()
        Config.objects.create(
            name="smplFrm",
            is_active=True,
            display_date=True,
            display_clock=True,
            image_refresh_interval=30000,
            image_transition_type="fade",
        )

    @patch("smplfrm.services.version_service.VersionService.get_version")
    def test_tag_version_renders_as_release_link(self, mock_get_version):
        """A tag version (starts with 'v') renders as a GitHub release link."""
        mock_get_version.return_value = "v1.0.0"
        response = self.client.get("/")
        content = response.content.decode()
        self.assertIn(
            'href="https://github.com/rickyphewitt/smplFrm/releases/tag/v1.0.0"',
            content,
        )
        self.assertIn("v1.0.0", content)

    @patch("smplfrm.services.version_service.VersionService.get_version")
    def test_hash_version_renders_as_commit_link(self, mock_get_version):
        """A hash version renders as a GitHub commit link."""
        mock_get_version.return_value = "abc1234"
        response = self.client.get("/")
        content = response.content.decode()
        self.assertIn(
            'href="https://github.com/rickyphewitt/smplFrm/commit/abc1234"',
            content,
        )
        self.assertIn("abc1234", content)

    @patch("smplfrm.services.version_service.VersionService.get_version")
    def test_unknown_version_renders_as_plain_text(self, mock_get_version):
        """The 'unknown' version renders as plain text with no version link."""
        mock_get_version.return_value = "unknown"
        response = self.client.get("/")
        content = response.content.decode()
        self.assertIn("unknown", content)
        self.assertNotIn("releases/tag/unknown", content)
        self.assertNotIn("commit/unknown", content)

    @patch("smplfrm.services.version_service.VersionService.get_version")
    def test_tag_version_link_opens_in_new_tab(self, mock_get_version):
        """Release links have target='_blank' and rel='noopener noreferrer'."""
        mock_get_version.return_value = "v2.0.0"
        response = self.client.get("/")
        content = response.content.decode()
        self.assertIn('target="_blank"', content)
        self.assertIn('rel="noopener noreferrer"', content)
        self.assertIn(
            'href="https://github.com/rickyphewitt/smplFrm/releases/tag/v2.0.0"',
            content,
        )

    @patch("smplfrm.services.version_service.VersionService.get_version")
    def test_hash_version_link_opens_in_new_tab(self, mock_get_version):
        """Commit links have target='_blank' and rel='noopener noreferrer'."""
        mock_get_version.return_value = "def5678"
        response = self.client.get("/")
        content = response.content.decode()
        self.assertIn('target="_blank"', content)
        self.assertIn('rel="noopener noreferrer"', content)
        self.assertIn(
            'href="https://github.com/rickyphewitt/smplFrm/commit/def5678"',
            content,
        )


class TestIndexViewAboutPageLinks(TestCase):
    """Tests that the About tab renders static links for GitHub and Wiki."""

    def setUp(self):
        """Ensure an active config exists so IndexView renders without error."""
        Config.objects.all().delete()
        Config.objects.create(
            name="smplFrm",
            is_active=True,
            display_date=True,
            display_clock=True,
            image_refresh_interval=30000,
            image_transition_type="fade",
        )

    @patch("smplfrm.services.version_service.VersionService.get_version")
    def test_github_repo_link_present(self, mock_get_version):
        """The About tab includes a link to the GitHub repository."""
        mock_get_version.return_value = "v1.0.0"
        response = self.client.get("/")
        content = response.content.decode()
        self.assertIn('href="https://github.com/rickyphewitt/smplFrm"', content)
        self.assertIn("rickyphewitt/smplFrm", content)

    @patch("smplfrm.services.version_service.VersionService.get_version")
    def test_wiki_link_present(self, mock_get_version):
        """The About tab includes a link to the GitHub wiki."""
        mock_get_version.return_value = "v1.0.0"
        response = self.client.get("/")
        content = response.content.decode()
        self.assertIn('href="https://github.com/rickyphewitt/smplFrm/wiki"', content)
        self.assertIn("smplFrm Wiki", content)

    @patch("smplfrm.services.version_service.VersionService.get_version")
    def test_static_links_open_in_new_tab(self, mock_get_version):
        """GitHub and Wiki links open in a new tab with noopener noreferrer."""
        mock_get_version.return_value = "v1.0.0"
        response = self.client.get("/")
        content = response.content.decode()
        # Find the GitHub link and verify attributes
        github_idx = content.index("rickyphewitt/smplFrm →")
        github_section = content[max(0, github_idx - 200) : github_idx]
        self.assertIn('target="_blank"', github_section)
        self.assertIn('rel="noopener noreferrer"', github_section)
        # Find the Wiki link and verify attributes
        wiki_idx = content.index("smplFrm Wiki")
        wiki_section = content[max(0, wiki_idx - 200) : wiki_idx]
        self.assertIn('target="_blank"', wiki_section)
        self.assertIn('rel="noopener noreferrer"', wiki_section)


class TestIndexViewThemeResolution(TestCase):
    """Tests that IndexView resolves the active config's theme into context."""

    def setUp(self):
        Config.objects.all().delete()

    def test_valid_theme_resolves_to_matching_stylesheet(self):
        """A config with a registered theme id resolves to that theme's stylesheet."""
        Config.objects.create(
            name="smplFrm",
            is_active=True,
            theme="gallery",
        )
        response = self.client.get("/")
        self.assertEqual(response.context["theme_stylesheet"], "css/theme-gallery.css")

    def test_retired_classic_theme_renders_gallery_with_one_warning(self):
        """A config still naming the retired Classic theme renders as Gallery.

        resolve() logs one warning for the request, and the page links only
        the Gallery stylesheet, so no leftover Classic file is requested.
        """
        Config.objects.create(
            name="smplFrm",
            is_active=True,
            theme="classic",
        )
        with self.assertLogs("smplfrm.themes", level="WARNING") as logs:
            response = self.client.get("/")
        self.assertEqual(len(logs.records), 1)
        self.assertIn("'classic'", logs.output[0])
        self.assertEqual(response.context["theme_stylesheet"], "css/theme-gallery.css")
        content = response.content.decode()
        self.assertIn("css/theme-gallery.css", content)
        self.assertNotIn("theme-classic", content)

    def test_invalid_theme_resolves_to_default_stylesheet(self):
        """A config with an unregistered theme id falls back to the default theme."""
        Config.objects.create(
            name="smplFrm",
            is_active=True,
            theme="not-a-real-theme",
        )
        response = self.client.get("/")
        self.assertEqual(response.context["theme_stylesheet"], "css/theme-gallery.css")

    def test_page_never_renders_empty_stylesheet_href(self):
        """The rendered page never contains an empty or unresolved stylesheet href."""
        Config.objects.create(
            name="smplFrm",
            is_active=True,
            theme="not-a-real-theme",
        )
        response = self.client.get("/")
        content = response.content.decode()
        self.assertNotIn('href=""', content)


class TestIndexViewThemePreloadFonts(TestCase):
    """Tests that IndexView emits the active theme's font preloads."""

    def setUp(self):
        Config.objects.all().delete()

    def _preload_links(self, content):
        return [
            line.strip() for line in content.splitlines() if 'rel="preload"' in line
        ]

    @patch.object(themes, "THEME_REGISTRY", [GalleryTheme, _NoPreloadTheme])
    def test_theme_without_preload_fonts_renders_no_preload_links(self):
        Config.objects.create(name="smplFrm", is_active=True, theme="no-preload")
        response = self.client.get("/")
        self.assertEqual(response.context["theme_preload_fonts"], ())
        self.assertEqual(self._preload_links(response.content.decode()), [])

    @patch.object(themes, "THEME_REGISTRY", [GalleryTheme, _PreloadingTheme])
    def test_each_preload_font_renders_one_crossorigin_font_link(self):
        Config.objects.create(name="smplFrm", is_active=True, theme="preloading")
        response = self.client.get("/")
        content = response.content.decode()

        links = self._preload_links(content)
        self.assertEqual(len(links), 2)
        for link, font in zip(links, _PreloadingTheme().preload_fonts):
            with self.subTest(font=font):
                self.assertIn(f"{font}", link)
                self.assertIn('as="font"', link)
                self.assertIn('type="font/woff2"', link)
                # Font preloads are always fetched in CORS mode; without
                # crossorigin the browser discards the preload and fetches twice.
                self.assertIn("crossorigin", link)

    @patch.object(themes, "THEME_REGISTRY", [GalleryTheme, _PreloadingTheme])
    def test_preloads_precede_the_stylesheets(self):
        Config.objects.create(name="smplFrm", is_active=True, theme="preloading")
        content = self.client.get("/").content.decode()
        self.assertLess(
            content.index('rel="preload"'), content.index('rel="stylesheet"')
        )

    @patch.object(themes, "THEME_REGISTRY", [GalleryTheme, _PreloadingTheme])
    def test_unknown_theme_falls_back_to_default_preloads(self):
        Config.objects.create(name="smplFrm", is_active=True, theme="gone")
        response = self.client.get("/")
        self.assertEqual(
            response.context["theme_preload_fonts"], GalleryTheme().preload_fonts
        )


class TestIndexViewEmptyLibraryCard(TestCase):
    """The page carries the empty-library card, filled in server-side."""

    def setUp(self):
        Config.objects.all().delete()
        Config.objects.create(name="smplFrm", is_active=True)

    def render(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        return response

    @override_settings(SMPL_FRM_LIBRARY_DIRS=["/app/library", "/app/assets"])
    def test_lists_each_library_path(self):
        response = self.render()
        self.assertEqual(
            response.context["library_dirs"], ["/app/library", "/app/assets"]
        )
        content = response.content.decode()
        self.assertIn(
            'smplFrm looks in <code class="setup-card-path">/app/library</code>',
            content,
        )
        self.assertIn(
            'smplFrm looks in <code class="setup-card-path">/app/assets</code>',
            content,
        )

    @override_settings(SMPL_FRM_IMAGE_FORMATS=["jpg", "jpeg", "png"])
    def test_lists_the_supported_formats(self):
        response = self.render()
        self.assertEqual(response.context["image_formats"], ".jpg, .jpeg or .png")
        self.assertIn("Use .jpg, .jpeg or .png", response.content.decode())

    @override_settings(SMPL_FRM_IMAGE_FORMATS=["jpg", "png"])
    def test_two_formats_join_with_or(self):
        self.assertEqual(self.render().context["image_formats"], ".jpg or .png")

    @override_settings(SMPL_FRM_IMAGE_FORMATS=["png"])
    def test_one_format_has_no_or(self):
        self.assertEqual(self.render().context["image_formats"], ".png")

    @override_settings(SMPL_FRM_LIBRARY_DIRS=["/app/<b>photos</b>"])
    def test_library_path_is_escaped(self):
        content = self.render().content.decode()
        self.assertIn("/app/&lt;b&gt;photos&lt;/b&gt;", content)
        self.assertNotIn("/app/<b>photos</b>", content)

    @override_settings(SMPL_FRM_LIBRARY_DIRS=["/app/library"])
    def test_filter_card_says_where_to_add_photos(self):
        self.assertIn(
            "If the folder is empty, add photos to "
            '<code class="setup-card-path">/app/library</code>',
            self.render().content.decode(),
        )

    @override_settings(SMPL_FRM_LIBRARY_DIRS=["/app/library", "/app/assets"])
    def test_filter_card_joins_several_paths_with_or(self):
        content = self.render().content.decode()
        self.assertIn(
            "If the folders are empty, add photos to "
            '<code class="setup-card-path">/app/library</code> or '
            '<code class="setup-card-path">/app/assets</code>',
            content,
        )
        self.assertNotIn("If the folder is empty", content)

    @override_settings(SMPL_FRM_LIBRARY_DIRS=["/app/library"])
    def test_filter_card_one_folder_is_singular(self):
        self.assertNotIn("If the folders are empty", self.render().content.decode())

    @override_settings(SMPL_FRM_LIBRARY_DIRS=["/app/library"])
    def test_empty_card_one_folder_is_singular(self):
        content = self.render().content.decode()
        self.assertIn("<li>Put photos in that folder</li>", content)
        self.assertNotIn("one of those folders", content)

    @override_settings(SMPL_FRM_LIBRARY_DIRS=["/app/library", "/app/assets"])
    def test_empty_card_several_folders_is_plural(self):
        content = self.render().content.decode()
        self.assertIn("<li>Put photos in one of those folders</li>", content)
        self.assertNotIn("Put photos in that folder", content)

    @override_settings(SMPL_FRM_LIBRARY_DIRS=["/app/<b>photos</b>"])
    def test_filter_card_path_is_escaped(self):
        content = self.render().content.decode()
        self.assertIn(
            "add photos to "
            '<code class="setup-card-path">/app/&lt;b&gt;photos&lt;/b&gt;</code>',
            content,
        )
        self.assertNotIn("<b>photos</b>", content)

    def test_cards_start_hidden_with_their_steps(self):
        content = self.render().content.decode()
        self.assertRegex(content, r'<div[^>]*id="setup-card-empty"[^>]*\bhidden\b')
        self.assertRegex(content, r'<div[^>]*id="setup-card-filter"[^>]*\bhidden\b')
        self.assertIn("No photos found", content)
        self.assertIn("Settings → Library → Rescan", content)
        self.assertIn("No photos match this filter", content)
        self.assertIn(
            "Or add photos with its tags, then Settings → Library → Rescan", content
        )


class _ScriptCollector(HTMLParser):
    """Collects every script element of a page as (id, type, text)."""

    def __init__(self):
        super().__init__()
        self.scripts = []
        self._current = None

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            attributes = dict(attrs)
            self._current = [attributes.get("id"), attributes.get("type"), ""]

    def handle_data(self, data):
        if self._current is not None:
            self._current[2] += data

    def handle_endtag(self, tag):
        if tag == "script" and self._current is not None:
            self.scripts.append(tuple(self._current))
            self._current = None


class TestIndexViewPluginListOutput(TestCase):
    """The active config's plugin list reaches the page as escaped JSON data."""

    PLUGINS = [
        "weather",
        "</script><b>x</b>",
        "a&b",
        "quote\" and 'apostrophe'",
        "line\u2028separator\u2029paragraph",
    ]

    def render(self, plugins):
        Config.objects.all().delete()
        Config.objects.create(name="smplFrm", is_active=True, plugins=plugins)
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        collector = _ScriptCollector()
        collector.feed(content)
        return content, collector.scripts

    def test_plugin_list_is_in_a_json_data_element(self):
        _, scripts = self.render(self.PLUGINS)
        data = [s for s in scripts if s[0] == "smpl-plugins"]
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0][1], "application/json")
        self.assertEqual(json.loads(data[0][2]), self.PLUGINS)

    def test_no_script_holds_the_special_characters_unescaped(self):
        content, scripts = self.render(self.PLUGINS)
        self.assertNotIn("</script><b>", content)
        self.assertNotIn("<b>x</b>", content)
        for _, _, text in scripts:
            for raw in ("<b>", "a&b", "\u2028", "\u2029"):
                self.assertNotIn(raw, text)
        data = next(s for s in scripts if s[0] == "smpl-plugins")
        self.assertNotIn("<", data[2])
        self.assertNotIn(">", data[2])
        self.assertNotIn("&", data[2])

    def test_page_config_script_does_not_carry_the_plugin_list(self):
        _, scripts = self.render(self.PLUGINS)
        config = [s for s in scripts if "SMPL_CONFIG" in s[2]]
        self.assertEqual(len(config), 1)
        self.assertNotIn("plugins", config[0][2])
        self.assertNotIn("weather", config[0][2])

    def test_normal_plugin_names_round_trip(self):
        _, scripts = self.render(["weather", "spotify"])
        data = next(s for s in scripts if s[0] == "smpl-plugins")
        self.assertEqual(json.loads(data[2]), ["weather", "spotify"])

    def test_empty_plugin_list_renders_an_empty_array(self):
        _, scripts = self.render([])
        data = next(s for s in scripts if s[0] == "smpl-plugins")
        self.assertEqual(json.loads(data[2]), [])
