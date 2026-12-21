"""The theme DOM contract: the hooks that stay stable for a theme.

A theme is a stylesheet applied to the one shared template. The element
ids, classes, shared control classes, data-* attributes, body classes, CSS
custom properties, and keyframe names listed here are the hooks a theme can
rely on. This module is the single source of the list. The DOM contract
tests check it against the rendered page and the static sources for every
registered theme, and docs/Themes.md publishes it.

Listed hooks are stable for 1.x: a hook may be added in any release, but
removing or renaming one breaks custom themes and needs CONTRACT_VERSION
2.0. A test compares the lists against a snapshot of 1.0 and fails on any
removal. Other settings-screen markup and nesting are not part of the
contract and may change in any 1.x release, so a theme styles a control by
its listed class, not by its position.

After editing a list, print the new hook section of docs/Themes.md and
paste it over the old one, between the theme-contract markers:

    cd src/smplfrm; uv run python -m smplfrm.themes.contract
"""

CONTRACT_VERSION = "1.0"

# Element ids in templates/index.html, read by main.js via getElementById or
# querySelector, or asserted directly in tests/javascript/*.js against the
# real template markup.
IDS = [
    "image-container",
    "progress-bar",
    "photo-date",
    "photo-date-group",
    "current-date",
    "current-date-group",
    "current-time",
    "current-time-group",
    "weather-group",
    "weather-temp",
    "bottom-bar",
    "spotify-bar",
    "spotify-now-playing",
    "logo-icon",
    "fullscreen-btn",
    "settings-modal",
    "close-modal",
    "settings-changed-notice",
    "settings-reload-now",
    "config-picker-item",
    "setting-config-picker",
    "setting-cache-timeout-hint",
    "setting-force-date-path-hint",
    "cancel-settings",
    "save-settings",
    "error-message",
    "main-actions",
    "setting-date",
    "setting-force-date-path",
    "setting-clock",
    "setting-timezone",
    "setting-theme",
    "setting-refresh",
    "setting-transition",
    "setting-zoom",
    "setting-transition-type",
    "setting-fill-mode",
    "setting-cache-timeout",
    "tab-display",
    "tab-presets",
    "tab-plugins",
    "tab-tasks",
    "preset-list-body",
    "preset-page-prev",
    "preset-page-next",
    "preset-page-info",
    "plugin-list-view",
    "plugin-list-body",
    "plugin-page-prev",
    "plugin-page-next",
    "plugin-page-info",
    "plugin-detail-view",
    "plugin-detail-name",
    "plugin-detail-form",
    "plugin-detail-save",
    "plugin-detail-back",
    "plugin-detail-actions",
    "task-list-body",
    "task-page-prev",
    "task-page-next",
    "task-page-info",
    "task-reset-count",
    "task-clear-cache",
    "task-rescan-library",
    "task-toast",
    "task-toast-text",
    "task-toast-bar",
    "tab-filters",
    "filter-list-view",
    "filter-switch-item",
    "filter-enabled-toggle",
    "filter-list-body",
    "filter-page-prev",
    "filter-page-next",
    "filter-page-info",
    "filter-new",
    "filter-detail-view",
    "filter-detail-title",
    "filter-detail-form",
    "filter-name",
    "filter-description",
    "filter-active",
    "filter-rules-section",
    "filter-rule-list-body",
    "filter-rule-page-prev",
    "filter-rule-page-next",
    "filter-rule-page-info",
    "filter-rule-add",
    "filter-rule-view",
    "filter-rule-title",
    "filter-tag-empty",
    "filter-tag-table",
    "filter-tag-list-body",
    "filter-tag-page-prev",
    "filter-tag-page-next",
    "filter-tag-page-info",
    "filter-detail-actions",
    "filter-detail-save",
    "filter-detail-back",
    "tab-frames",
    "frames-view-switch",
    "frames-view-frames",
    "frames-view-groups",
    "frame-list-view",
    "frame-list-body",
    "frame-page-prev",
    "frame-page-next",
    "frame-page-info",
    "group-list-view",
    "group-list-body",
    "group-delete-confirm",
    "group-delete-confirm-text",
    "group-delete-confirm-yes",
    "group-delete-confirm-no",
    "group-page-prev",
    "group-page-next",
    "group-page-info",
    "group-new",
    "frame-detail-view",
    "frame-detail-title",
    "frame-detail-form",
    "frame-name",
    "frame-description",
    "frame-device-type",
    "frame-keep-awake",
    "frame-touch-enabled",
    "frame-group",
    "group-detail-view",
    "group-detail-title",
    "group-detail-form",
    "group-name",
    "group-config",
    "group-frames-note",
    "frames-detail-actions",
    "frames-detail-save",
    "frames-detail-back",
    "tab-groups",
    "tab-menu-btn",
    "tab-menu-list",
    "tab-group-frame",
    "tab-group-all-frames",
    "tab-group-system",
    "middle-section",
    "setup-card-empty",
    "setup-card-filter",
    "setup-card-filter-line",
    "setup-card-filter-step",
]

# Classes in templates/index.html: read by main.js via classList or
# querySelector(All), or named in ai/architecture.md as what a theme styles.
CLASSES = [
    "info-group",
    "group-separator",
    "tab-btn",
    "tab-content",
    "task-toast",
    "splash-logo",
    "setup-card",
    "setup-card-title",
    "setup-card-line",
    "setup-card-steps",
    "setup-card-path",
    "fullscreen-btn",
    "setting-hint",
    "edit-default-config",
    "tab-group",
    "tab-group-heading",
    "tab-menu-btn",
    "tab-menu-list",
    "tab-menu-group",
    "tab-menu-current",
]

# Shared control classes in templates/index.html. Both shipped themes style
# them, and a custom theme needs them to restyle a control wherever it sits
# in the settings screen. btn-secondary is also swapped with btn-primary by
# main.js. Layout and section classes are left out on purpose.
CONTROL_CLASSES = [
    "btn",
    "btn-primary",
    "btn-secondary",
    "close-btn",
    "toggle-switch",
    "slider",
    "select-input",
    "number-input",
    "modal-content",
]

# data-* attributes in templates/index.html, read via element.dataset.
DATA_ATTRS = [
    "data-config-id",
    "data-config-name",
    "data-tab",
]

# Classes main.js sets on <body>.
BODY_CLASSES = [
    "photo-changed",
    "cursor-idle",
]

# Classes the static JavaScript adds and removes on elements other than
# <body>. JavaScript toggles other classes too; only these are contract
# hooks. "active" marks the selected tab and its panel (.tab-btn.active,
# .tab-content.active); "show" marks a visible toast or #error-message;
# "frame-health" marks a frame's health in the Frames tab list, with one of
# "frame-health-ok", "frame-health-stale" or "frame-health-asleep" beside it.
STATE_CLASSES = [
    "has-setup-card",
    "setup-card-in",
    "setup-card-swap-in",
    "setup-card-out",
    "setup-card-leave",
    "rate-limit-toast",
    "app-toast",
    "active",
    "show",
    "frame-health",
    "frame-health-ok",
    "frame-health-stale",
    "frame-health-asleep",
]

# CSS custom properties set by main.js or defined in base.css for themes
# to read.
CUSTOM_PROPERTIES = [
    "--progress",
    "--card-glide",
    "--card-fade-in",
    "--card-fade-in-delay",
    "--card-swap-out",
    "--card-leave",
]

# Keyframe names main.js assigns as animation strings in applyTransition()
# and fadeInImage(). Theme-neutral slideshow behaviour, not theme styling:
# base.css or the theme stylesheet must define each one.
KEYFRAMES = [
    "fadeIn",
    "slideInLeft",
    "slideInRight",
    "zoomInTransition",
    "zoomIn",
]

# Category name, docs heading, and list, in the order docs/Themes.md shows them.
CATEGORIES = [
    ("ids", "Element ids", IDS),
    ("classes", "Classes in the markup", CLASSES),
    ("control_classes", "Shared control classes", CONTROL_CLASSES),
    ("data_attrs", "Data attributes", DATA_ATTRS),
    ("body_classes", "Body classes", BODY_CLASSES),
    ("state_classes", "State classes", STATE_CLASSES),
    ("custom_properties", "CSS custom properties", CUSTOM_PROPERTIES),
    ("keyframes", "Keyframes", KEYFRAMES),
]

DOCS_START = "<!-- theme-contract:start -->"
DOCS_END = "<!-- theme-contract:end -->"


def as_dict():
    """Return the contract as {category: [hook, ...]}, for snapshots."""
    return {key: list(hooks) for key, _, hooks in CATEGORIES}


def render_markdown():
    """Return the hook section of docs/Themes.md, markers included."""
    lines = [DOCS_START, "", f"Contract version: **{CONTRACT_VERSION}**", ""]
    for _, heading, hooks in CATEGORIES:
        lines.append(f"### {heading}")
        lines.append("")
        lines.extend(f"- `{hook}`" for hook in hooks)
        lines.append("")
    lines.append(DOCS_END)
    return "\n".join(lines)


if __name__ == "__main__":
    print(render_markdown())
