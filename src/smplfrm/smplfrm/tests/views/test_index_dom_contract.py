"""DOM contract test for the index page.

The hooks live in one list, smplfrm/themes/contract.py, published as
docs/Themes.md. These tests render `/` once per registered theme and once
for a test-only fixture theme, each through its own active config, and
assert that every element id, class, and data-* attribute in the list is in
the rendered markup. They also check that the static JavaScript and base.css
still provide the body classes, state classes, custom properties, and
keyframe names, and that each theme stylesheet carries the rules a check can
read: a `prefers-reduced-motion` block and a `:focus-visible` rule.

Every theme is only a stylesheet applied to this one template, so these
hooks are the interface between the markup, main.js, and every theme. None
of them may move, be renamed, or disappear in 1.x when a stylesheet changes
or a theme is added; a snapshot of the 1.0 list guards against removals.

The page also must not carry the unused layout wrappers `#top-bar`,
`#top-left-box`, `#top-center-box`, and `#top-right-box`. Nothing in
JavaScript reads them, and a theme that relied on them for inherited styles
would break in any template that omits them, so their absence is asserted.
"""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

from django.contrib.staticfiles import finders
from django.test import SimpleTestCase, TestCase

from smplfrm.models import Config
from smplfrm.themes import THEME_REGISTRY, contract, get_all_themes
from smplfrm.tests.themes.fixture_theme import (
    FIXTURE_CSS_PATH,
    ContractFixtureTheme,
    registry_with_fixture,
)

EXPECTED_IDS = contract.IDS
EXPECTED_CLASSES = contract.CLASSES
EXPECTED_CONTROL_CLASSES = contract.CONTROL_CLASSES
EXPECTED_DATA_ATTRS = contract.DATA_ATTRS
EXPECTED_BODY_CLASSES = contract.BODY_CLASSES
EXPECTED_STATE_CLASSES = contract.STATE_CLASSES
EXPECTED_CUSTOM_PROPERTIES = contract.CUSTOM_PROPERTIES
EXPECTED_KEYFRAMES = contract.KEYFRAMES

SMPLFRM_DIR = Path(__file__).resolve().parent.parent.parent
STATIC_DIR = SMPLFRM_DIR / "static"
BASE_CSS_PATH = STATIC_DIR / "css" / "base.css"
DOCS_DIR = SMPLFRM_DIR.parents[2] / "docs"
SNAPSHOT_PATH = SMPLFRM_DIR / "tests" / "themes" / "theme_contract_snapshot.json"


def strip_css_comments(css_text):
    return re.sub(r"/\*.*?\*/", "", css_text, flags=re.S)


def theme_css_text(theme):
    """Return a theme's stylesheet source, comments stripped."""
    if isinstance(theme, ContractFixtureTheme):
        path = FIXTURE_CSS_PATH
    else:
        path = Path(finders.find(theme.stylesheet))
    return strip_css_comments(path.read_text())


def static_js_text():
    """Return the source of every first-party static/**/*.js file.

    Minified files (``*.min.js``) are vendored, not ours, so they are skipped.
    """
    return "".join(
        path.read_text()
        for path in sorted(STATIC_DIR.rglob("*.js"))
        if not path.name.endswith(".min.js")
    )


def strip_js_comments(js_text):
    """Drop ``/* */`` comments and whole-line ``//`` comments.

    shortcut: a ``//`` comment after code on the same line is kept, because
    telling it from ``//`` inside a string (a URL) needs a JS tokenizer. Use
    one if a hook is ever named only in such a trailing comment.
    """
    js_text = re.sub(r"/\*.*?\*/", "", js_text, flags=re.S)
    return re.sub(r"^\s*//.*$", "", js_text, flags=re.M)


class PageHooks(HTMLParser):
    """Collects the ids, class tokens and data-* names of real tags.

    HTMLParser hands comments and <script> bodies over as text, never as
    tags, so a hook named only there does not count.
    """

    def __init__(self, html):
        super().__init__()
        self.ids = set()
        self.classes = set()
        self.data_attrs = set()
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name == "id" and value:
                self.ids.add(value)
            elif name == "class" and value:
                self.classes.update(value.split())
            elif name.startswith("data-"):
                self.data_attrs.add(name)

    handle_startendtag = handle_starttag


def has_keyframes(css_text, name):
    """True when css_text defines ``@keyframes name`` with that exact name."""
    return re.search(rf"@keyframes\s+{re.escape(name)}\s*\{{", css_text) is not None


def has_focus_visible_rule(css_text):
    """True when some selector styles ``:focus-visible`` itself.

    ``:not(:focus-visible)`` selects the opposite state (often to remove an
    outline), so it is dropped before the search.
    """
    css_text = re.sub(r":not\(\s*:focus-visible\s*\)", "", css_text)
    return re.search(r":focus-visible[^{}]*\{", css_text) is not None


def create_active_config(theme_id):
    Config.objects.all().delete()
    return Config.objects.create(
        name="smplFrm Default",
        is_active=True,
        display_date=True,
        display_clock=True,
        image_refresh_interval=30000,
        image_transition_type="fade",
        theme=theme_id,
    )


class ThemeFixtureMixin:
    """Registers the fixture theme beside the shipped ones for each test."""

    def setUp(self):
        super().setUp()
        patcher = registry_with_fixture()
        patcher.start()
        self.addCleanup(patcher.stop)
        self.themes = get_all_themes()


class TestIndexDomContract(ThemeFixtureMixin, TestCase):
    """Guards the DOM hooks that `main.js`, the JS suite, and themes rely on."""

    def render(self, theme):
        create_active_config(theme.id)
        return self.client.get("/").content.decode()

    def render_hooks(self, theme):
        return PageHooks(self.render(theme))

    def test_runs_for_every_registered_theme_and_the_fixture(self):
        ids = [theme.id for theme in self.themes]
        expected = [cls().id for cls in THEME_REGISTRY] + [ContractFixtureTheme().id]
        self.assertEqual(ids, expected)

    def test_page_loads_the_configured_theme_stylesheet(self):
        for theme in self.themes:
            with self.subTest(theme=theme.id):
                self.assertIn(theme.stylesheet, self.render(theme))

    def test_expected_ids_present(self):
        for theme in self.themes:
            hooks = self.render_hooks(theme)
            for element_id in EXPECTED_IDS:
                with self.subTest(theme=theme.id, element_id=element_id):
                    self.assertIn(
                        element_id,
                        hooks.ids,
                        f"Theme contract hook id {element_id!r} is missing from "
                        f"the page rendered with theme {theme.id!r}.",
                    )

    def test_expected_classes_present(self):
        for theme in self.themes:
            hooks = self.render_hooks(theme)
            for class_name in EXPECTED_CLASSES + EXPECTED_CONTROL_CLASSES:
                with self.subTest(theme=theme.id, class_name=class_name):
                    self.assertIn(
                        class_name,
                        hooks.classes,
                        f"Theme contract hook class {class_name!r} is missing "
                        f"from the page rendered with theme {theme.id!r}.",
                    )

    def test_expected_data_attributes_present(self):
        for theme in self.themes:
            hooks = self.render_hooks(theme)
            for attr in EXPECTED_DATA_ATTRS:
                with self.subTest(theme=theme.id, attr=attr):
                    self.assertIn(
                        attr,
                        hooks.data_attrs,
                        f"Theme contract hook attribute {attr!r} is missing "
                        f"from the page rendered with theme {theme.id!r}.",
                    )

    def test_body_and_state_classes_set_by_static_js(self):
        js_text = strip_js_comments(static_js_text())
        for class_name in EXPECTED_BODY_CLASSES + EXPECTED_STATE_CLASSES:
            with self.subTest(class_name=class_name):
                self.assertRegex(
                    js_text,
                    rf"['\"`]{re.escape(class_name)}['\"`]",
                    f"Theme contract hook class {class_name!r} is no longer "
                    "set by any static/*.js file.",
                )

    def test_custom_properties_provided(self):
        """Each property is set by static JS or defined in base.css."""
        js_text = static_js_text()
        base_css = strip_css_comments(BASE_CSS_PATH.read_text())
        for prop in EXPECTED_CUSTOM_PROPERTIES:
            with self.subTest(prop=prop):
                provided = f"'{prop}'" in js_text or f"{prop}:" in base_css
                self.assertTrue(
                    provided,
                    f"Theme contract hook property {prop!r} is neither set by "
                    "static/*.js nor defined in base.css.",
                )

    def test_keyframes_present_for_every_theme(self):
        """The slideshow keyframes exist in base.css or the theme stylesheet.

        Reads the static source files directly rather than fetching through
        the test client, since static assets are served by Whitenoise outside
        the Django test client's URL space in this project's configuration.
        """
        base_css = strip_css_comments(BASE_CSS_PATH.read_text())
        for theme in self.themes:
            css_text = base_css + theme_css_text(theme)
            for keyframe in EXPECTED_KEYFRAMES:
                with self.subTest(theme=theme.id, keyframe=keyframe):
                    self.assertTrue(
                        has_keyframes(css_text, keyframe),
                        f"Theme contract keyframe {keyframe!r} is in neither "
                        f"base.css nor the stylesheet of theme {theme.id!r}.",
                    )


class TestThemeStylesheetRules(ThemeFixtureMixin, SimpleTestCase):
    """The theme contract rules a check can read from each stylesheet."""

    # shortcut: checks that the block exists, not that it stops any motion;
    # an empty block passes. Review checks the contents.
    def test_every_theme_has_a_reduced_motion_block(self):
        pattern = re.compile(r"@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)")
        for theme in self.themes:
            with self.subTest(theme=theme.id):
                self.assertRegex(
                    theme_css_text(theme),
                    pattern,
                    f"Theme {theme.id!r} has no "
                    "@media (prefers-reduced-motion: reduce) block.",
                )

    # shortcut: checks that one :focus-visible rule exists, not that it
    # covers every control or draws a visible indicator. Review checks that.
    def test_every_theme_has_a_focus_visible_rule(self):
        for theme in self.themes:
            with self.subTest(theme=theme.id):
                self.assertTrue(
                    has_focus_visible_rule(theme_css_text(theme)),
                    f"Theme {theme.id!r} has no :focus-visible rule.",
                )

    def test_static_js_never_names_a_theme(self):
        js_text = static_js_text()
        for theme in self.themes:
            with self.subTest(theme=theme.id):
                self.assertNotRegex(
                    js_text,
                    rf"\b{re.escape(theme.id)}\b",
                    f"A static/*.js file names theme {theme.id!r}; main.js must "
                    "never branch on the active theme.",
                )


class TestContractMatchers(SimpleTestCase):
    """The matchers above reject near misses that a substring check accepts."""

    def test_keyframe_prefix_does_not_count(self):
        css = "@keyframes zoomInTransition { from { opacity: 0; } }"
        self.assertTrue(has_keyframes(css, "zoomInTransition"))
        self.assertFalse(has_keyframes(css, "zoomIn"))

    def test_not_focus_visible_does_not_count(self):
        self.assertFalse(has_focus_visible_rule(".btn:not(:focus-visible) { }"))
        self.assertTrue(has_focus_visible_rule(".btn:focus-visible { }"))

    def test_id_must_be_its_own_attribute(self):
        self.assertNotIn("bottom-bar", PageHooks('<div data-for-id="bottom-bar">').ids)
        self.assertNotIn("bottom-bar", PageHooks('<p>id="bottom-bar"</p>').ids)
        self.assertIn("bottom-bar", PageHooks("<div class='x' id='bottom-bar'>").ids)

    def test_id_in_comment_or_script_does_not_count(self):
        html = (
            '<!-- <div id="bottom-bar"> -->'
            "<script>const t = '<div id=\"bottom-bar\">';</script>"
        )
        self.assertNotIn("bottom-bar", PageHooks(html).ids)

    def test_class_matches_whole_tokens(self):
        hooks = PageHooks('<a class="btn-primary  wide">')
        self.assertNotIn("btn", hooks.classes)
        self.assertEqual(hooks.classes, {"btn-primary", "wide"})

    def test_data_attribute_matches_whole_name(self):
        self.assertNotIn("data-tab", PageHooks('<a data-tab-x="1">').data_attrs)
        self.assertIn("data-tab", PageHooks('<a data-tab="1">').data_attrs)

    def test_js_comments_do_not_count(self):
        js = "/* add('gone') */\n  // add('gone')\nadd('kept'); // ok"
        stripped = strip_js_comments(js)
        self.assertNotIn("'gone'", stripped)
        self.assertIn("'kept'", stripped)


class TestFixtureThemeUsesOnlyContractHooks(SimpleTestCase):
    """The fixture theme reaches the page through contract hooks alone."""

    def setUp(self):
        css_text = theme_css_text(ContractFixtureTheme())
        selectors = [
            text
            for text in re.findall(r"([^{}]+)\{", css_text)
            if not text.strip().startswith("@")
        ]
        self.ids = {i for s in selectors for i in re.findall(r"#([A-Za-z][\w-]*)", s)}
        self.classes = {
            c for s in selectors for c in re.findall(r"\.([A-Za-z][\w-]*)", s)
        }
        self.properties = set(re.findall(r"var\(\s*(--[\w-]+)", css_text))
        self.animations = set(re.findall(r"animation-name\s*:\s*([\w-]+)", css_text))

    def test_ids_are_contract_hooks(self):
        self.assertTrue(self.ids)
        self.assertLessEqual(self.ids, set(EXPECTED_IDS))

    def test_classes_are_contract_hooks(self):
        allowed = set(
            EXPECTED_CLASSES
            + EXPECTED_CONTROL_CLASSES
            + EXPECTED_BODY_CLASSES
            + EXPECTED_STATE_CLASSES
        )
        self.assertTrue(self.classes)
        self.assertLessEqual(self.classes, allowed)

    def test_custom_properties_are_contract_hooks(self):
        self.assertTrue(self.properties)
        self.assertLessEqual(self.properties, set(EXPECTED_CUSTOM_PROPERTIES))

    def test_animation_names_are_contract_keyframes(self):
        self.assertTrue(self.animations)
        self.assertLessEqual(self.animations, set(EXPECTED_KEYFRAMES))


class TestThemeContractDocs(SimpleTestCase):
    """docs/Themes.md publishes exactly the list in smplfrm/themes/contract.py."""

    def test_themes_page_matches_the_contract_list(self):
        page = (DOCS_DIR / "Themes.md").read_text()
        start = page.find(contract.DOCS_START)
        end = page.find(contract.DOCS_END)
        self.assertNotEqual(start, -1, "docs/Themes.md has no start marker")
        self.assertNotEqual(end, -1, "docs/Themes.md has no end marker")
        self.assertEqual(
            page[start : end + len(contract.DOCS_END)],
            contract.render_markdown(),
            "docs/Themes.md and smplfrm/themes/contract.py differ. Regenerate "
            "the section with: cd src/smplfrm; "
            "uv run python -m smplfrm.themes.contract",
        )

    def test_home_page_links_themes_page(self):
        self.assertIn("(Themes)", (DOCS_DIR / "Home.md").read_text())


class TestThemeContractStability(SimpleTestCase):
    """A hook removed or renamed since the snapshot needs a major version.

    Custom themes rely on every listed hook of their major version, so removing or
    renaming one is a breaking change. Additions pass without touching the
    snapshot.
    """

    def setUp(self):
        self.snapshot = json.loads(SNAPSHOT_PATH.read_text())

    def test_snapshot_matches_the_contract_major_version(self):
        major = contract.CONTRACT_VERSION.split(".")[0]
        snapshot_major = self.snapshot["version"].split(".")[0]
        self.assertEqual(
            major,
            snapshot_major,
            f"CONTRACT_VERSION is {contract.CONTRACT_VERSION} but "
            f"{SNAPSHOT_PATH.name} is for {self.snapshot['version']}. After a "
            "breaking change, add its note to docs/Themes.md and replace the "
            "snapshot with smplfrm.themes.contract.as_dict().",
        )

    def test_no_hook_removed_or_renamed(self):
        current = contract.as_dict()
        for category, hooks in self.snapshot["hooks"].items():
            with self.subTest(category=category):
                removed = sorted(set(hooks) - set(current.get(category, [])))
                self.assertEqual(
                    removed,
                    [],
                    f"Theme contract {category} removed or renamed: {removed}. "
                    "Custom themes rely on every listed hook in this major version: "
                    "restore it, or make it a 2.0 change by setting "
                    "CONTRACT_VERSION, adding a note to docs/Themes.md, and "
                    f"replacing {SNAPSHOT_PATH.name}.",
                )

    def test_breaking_versions_have_a_docs_note(self):
        major = int(contract.CONTRACT_VERSION.split(".")[0])
        page = (DOCS_DIR / "Themes.md").read_text()
        for version in range(2, major + 1):
            with self.subTest(version=version):
                self.assertIn(f"## Changes in {version}.0", page)


class TestIndexSelfContainment(TestCase):
    """No runtime requests to third-party CDNs; every asset is self-hosted."""

    def setUp(self):
        Config.objects.all().delete()
        Config.objects.create(
            name="smplFrm Default",
            is_active=True,
            display_date=True,
            display_clock=True,
            image_refresh_interval=30000,
            image_transition_type="fade",
        )

    def test_no_cdn_references_in_rendered_page(self):
        response = self.client.get("/")
        content = response.content.decode()
        for forbidden in ("googleapis", "gstatic", "jsdelivr"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, content)


class TestIndexSharedMarkup(TestCase):
    """Guards the shared markup: no unused wrappers, well-formed theme-neutral hooks."""

    def setUp(self):
        Config.objects.all().delete()
        Config.objects.create(
            name="smplFrm Default",
            is_active=True,
            display_date=True,
            display_clock=True,
            image_refresh_interval=30000,
            image_transition_type="fade",
        )

    def test_unused_wrappers_absent(self):
        response = self.client.get("/")
        content = response.content.decode()
        for wrapper_id in (
            "top-bar",
            "top-left-box",
            "top-center-box",
            "top-right-box",
        ):
            with self.subTest(wrapper_id=wrapper_id):
                self.assertNotIn(f'id="{wrapper_id}"', content)

    def test_spotify_bar_is_not_self_closed(self):
        """The spotify-bar div must open and close separately.

        A self-closed `<div ... />` is parsed by browsers as an open tag,
        nesting the following `.info-group` inside it instead of beside it.
        """
        response = self.client.get("/")
        content = response.content.decode()
        self.assertNotIn('id="spotify-bar" style="display: none;" />', content)
        self.assertIn("</div>", content)


class TestIndexDialogSemantics(TestCase):
    """Guards theme-neutral accessibility: dialog semantics and labelling."""

    def setUp(self):
        Config.objects.all().delete()
        Config.objects.create(
            name="smplFrm Default",
            is_active=True,
            display_date=True,
            display_clock=True,
            image_refresh_interval=30000,
            image_transition_type="fade",
        )

    def test_settings_modal_has_dialog_role_and_accessible_name(self):
        response = self.client.get("/")
        content = response.content.decode()
        self.assertIn('role="dialog"', content)
        self.assertIn('aria-modal="true"', content)
        self.assertIn("aria-labelledby=", content)

    def test_logo_icon_is_a_real_button(self):
        """#logo-icon must be a <button>, not a styled <div>, for keyboard access."""
        response = self.client.get("/")
        content = response.content.decode()
        self.assertRegex(content, r'<button[^>]*id="logo-icon"')

    def test_icon_only_controls_have_aria_label(self):
        response = self.client.get("/")
        content = response.content.decode()
        logo_tag = re.search(r"<button[^>]*id=\"logo-icon\"[^>]*>", content).group(0)
        close_tag = re.search(r"<button[^>]*id=\"close-modal\"[^>]*>", content).group(0)
        self.assertIn("aria-label=", logo_tag)
        self.assertIn("aria-label=", close_tag)

    def test_fullscreen_button_is_a_hidden_labelled_button(self):
        """keepAwake.js unhides it only where the Fullscreen API exists."""
        response = self.client.get("/")
        content = response.content.decode()
        tag = re.search(r"<button[^>]*id=\"fullscreen-btn\"[^>]*>", content)
        self.assertIsNotNone(tag, "#fullscreen-btn must be a <button>")
        self.assertIn('type="button"', tag.group(0))
        self.assertIn('aria-label="Enter fullscreen"', tag.group(0))
        self.assertRegex(tag.group(0), r"\shidden[\s>]")
