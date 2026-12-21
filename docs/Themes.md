# Themes

A theme is a stylesheet applied to the one shared page. It sets colors, type, corners and motion. It never changes the page markup or JavaScript. Pick the active theme in the [Settings](Settings#display) modal; each saved config keeps its own theme.

This page is for anyone writing a custom or community theme. It lists the rules a theme must follow and the hooks (ids, classes, shared control classes, attributes, properties and keyframes) that stay stable for a theme.

## Writing a theme

Today a theme ships in the image, so adding one is a code change:

1. Add a CSS file under `src/smplfrm/smplfrm/static/css/`, styled against the hooks below.
2. Add a `Theme` subclass under `src/smplfrm/smplfrm/themes/` with `id`, `label`, `description` and `stylesheet`, plus `preload_fonts` if it uses web fonts.
3. Add the class to `THEME_REGISTRY` in `src/smplfrm/smplfrm/themes/__init__.py`.
4. Run `make test`. The contract tests render the page with your theme and check it against this page.

`base.css` loads first and owns the layout, the corner toasts, the setup-card motion and the slideshow keyframes. Your stylesheet loads after it.

## Rules

Every theme must meet these rules. Tests check the ones marked **Tested**; review checks the rest.

| Rule | Checked by |
|------|------------|
| A `@media (prefers-reduced-motion: reduce)` block that stops decorative motion but leaves the slideshow transitions alone | **Tested** (block present) |
| A visible focus indicator on every control, with at least one `:focus-visible` rule (toggle switches need `input:focus-visible + .slider`) | **Tested** (rule present) |
| No theme id in any `static/*.js` file: JavaScript never branches on the theme | **Tested** |
| WCAG AA contrast for all text, including text drawn over a white photo | Review |
| A layout that holds under 768px wide | Review |
| Read `--progress` on `#progress-bar`, or leave out a progress indicator on purpose | Review |
| One accent hue and one corner-radius scale | Review |

## Signals from the page

- `--progress` on `#progress-bar` is a number from 0 to 1, updated 100 times per photo.
- `body.photo-changed` is replayed each time a new photo shows, so `body.photo-changed #bottom-bar { animation: ... }` restarts on every photo.
- `.active` marks the selected tab (`.tab-btn.active`) and the shown tab panel (`.tab-content.active`). `.show` marks a visible toast or `#error-message`.
- On the Presets tab, the default config's status is a `.badge-active` reading **Default**. `base.css` draws a small square mark before it with `#preset-list-body .badge-active::before`; Gallery rounds it into a dot in the accent colour. Set its `background` and `border-radius` to restyle it.
- While the settings window edits a config other than the default, `#setting-cache-timeout-hint` and `#setting-force-date-path-hint` (class `.setting-hint`) lose their `hidden` attribute. Each holds a `.edit-default-config` button that switches the picker to the default config.
- The settings window's tabs sit in `#tab-menu-list`, in three `.tab-group` blocks (Frame, All frames, System). Each holds a `.tab-group-heading` and the `.tab-btn` buttons of its tabs, and is a `role="group"` named by its heading. The active `.tab-btn` has `.active` and `aria-current="true"`. `#tab-menu-btn` (`.tab-menu-btn`) is a button that names the open tab: `.tab-menu-group` holds its group and `.tab-menu-current` its name. It has `aria-expanded` and controls `#tab-menu-list`. `base.css` hides the button and shows every group, each group's tabs in a row under its heading. A theme that wants a menu on narrow screens shows the button, hides `#tab-menu-list`, and shows it again with `#tab-menu-btn[aria-expanded="true"] + #tab-menu-list`. Gallery does this at 767px and below. Every tab, including Groups, has a `.tab-btn[data-tab]` and a `#tab-<name>` panel.
- On the Frames tab, each frame's health in the list is a `.frame-health` word with one of `.frame-health-ok`, `.frame-health-stale` or `.frame-health-asleep`. Colour them by how much a frame needs a look, and keep the word: it is the text, so colour is never the only signal. Groups is a tab of its own (`#tab-groups`), so `#frames-view-switch`, which holds the Frames and Groups buttons, has the `hidden` attribute. Each button opens the tab of the same name. Style it with `#frames-view-switch:not([hidden])` and leave `display` to `base.css` while it is hidden. `#group-delete-confirm` is the question that asks before a group is deleted. It has the `hidden` attribute until it is shown, so style it with `#group-delete-confirm:not([hidden])` and leave `display` to `base.css` while it is hidden.
- `#fullscreen-btn` starts with the `hidden` attribute. `keepAwake.js` removes it only when the browser has the Fullscreen API, and swaps its icon and `aria-label` on entering and leaving fullscreen. `base.css` places it below the logo; move it with `top`, `right`, `bottom` and `left`. Leave `display` to `base.css`, which keeps the button hidden where fullscreen cannot work.
- `#photo-date-group` gets an inline `display: none` when the photo on screen has no date, and when the photo date is turned off. Decoration drawn on the group, such as a rule under the date, therefore never shows with no date above it. Do not set `display` on `#photo-date-group`.
- `body.cursor-idle` is set after 30 seconds without mouse movement. `base.css` already hides the cursor, so a theme needs no rule.
- The corner toasts (`.task-toast`, `.rate-limit-toast`, `.app-toast`) are placed by `base.css`. Style them with ordinary selectors.
- The setup cards (`#setup-card-empty`, `#setup-card-filter`) get one motion class at a time (`.setup-card-in`, `.setup-card-swap-in`, `.setup-card-out`, `.setup-card-leave`), and `#middle-section` gets `.has-setup-card`. List the four motion classes in your reduced-motion `animation: none` rule and `.splash-logo` in its `transition: none` rule. Do not set `display` on `.setup-card`.

## Stability

The hooks listed below are stable for all of 1.x. A release may add hooks, but it never removes or renames one before 2.0. A test fails if a hook is removed from the page or from this list, so a breaking change cannot land by accident.

Other settings-screen markup and nesting are not part of the contract and may change in any 1.x release. Style a control by its listed class (for example `.btn` or `.toggle-switch input:focus-visible + .slider`), not by where it sits on the page.

## Hooks

The list below is generated from `src/smplfrm/smplfrm/themes/contract.py`, and a test fails if the two differ. To regenerate it, run `cd src/smplfrm; uv run python -m smplfrm.themes.contract` and paste the output over this section.

<!-- theme-contract:start -->

Contract version: **1.0**

### Element ids

- `image-container`
- `progress-bar`
- `photo-date`
- `photo-date-group`
- `current-date`
- `current-date-group`
- `current-time`
- `current-time-group`
- `weather-group`
- `weather-temp`
- `bottom-bar`
- `spotify-bar`
- `spotify-now-playing`
- `logo-icon`
- `fullscreen-btn`
- `settings-modal`
- `close-modal`
- `settings-changed-notice`
- `settings-reload-now`
- `config-picker-item`
- `setting-config-picker`
- `setting-cache-timeout-hint`
- `setting-force-date-path-hint`
- `cancel-settings`
- `save-settings`
- `error-message`
- `main-actions`
- `setting-date`
- `setting-force-date-path`
- `setting-clock`
- `setting-timezone`
- `setting-theme`
- `setting-refresh`
- `setting-transition`
- `setting-zoom`
- `setting-transition-type`
- `setting-fill-mode`
- `setting-cache-timeout`
- `tab-display`
- `tab-presets`
- `tab-plugins`
- `tab-tasks`
- `preset-list-body`
- `preset-page-prev`
- `preset-page-next`
- `preset-page-info`
- `plugin-list-view`
- `plugin-list-body`
- `plugin-page-prev`
- `plugin-page-next`
- `plugin-page-info`
- `plugin-detail-view`
- `plugin-detail-name`
- `plugin-detail-form`
- `plugin-detail-save`
- `plugin-detail-back`
- `plugin-detail-actions`
- `task-list-body`
- `task-page-prev`
- `task-page-next`
- `task-page-info`
- `task-reset-count`
- `task-clear-cache`
- `task-rescan-library`
- `task-toast`
- `task-toast-text`
- `task-toast-bar`
- `tab-filters`
- `filter-list-view`
- `filter-switch-item`
- `filter-enabled-toggle`
- `filter-list-body`
- `filter-page-prev`
- `filter-page-next`
- `filter-page-info`
- `filter-new`
- `filter-detail-view`
- `filter-detail-title`
- `filter-detail-form`
- `filter-name`
- `filter-description`
- `filter-active`
- `filter-rules-section`
- `filter-rule-list-body`
- `filter-rule-page-prev`
- `filter-rule-page-next`
- `filter-rule-page-info`
- `filter-rule-add`
- `filter-rule-view`
- `filter-rule-title`
- `filter-tag-empty`
- `filter-tag-table`
- `filter-tag-list-body`
- `filter-tag-page-prev`
- `filter-tag-page-next`
- `filter-tag-page-info`
- `filter-detail-actions`
- `filter-detail-save`
- `filter-detail-back`
- `tab-frames`
- `frames-view-switch`
- `frames-view-frames`
- `frames-view-groups`
- `frame-list-view`
- `frame-list-body`
- `frame-page-prev`
- `frame-page-next`
- `frame-page-info`
- `group-list-view`
- `group-list-body`
- `group-delete-confirm`
- `group-delete-confirm-text`
- `group-delete-confirm-yes`
- `group-delete-confirm-no`
- `group-page-prev`
- `group-page-next`
- `group-page-info`
- `group-new`
- `frame-detail-view`
- `frame-detail-title`
- `frame-detail-form`
- `frame-name`
- `frame-description`
- `frame-device-type`
- `frame-keep-awake`
- `frame-touch-enabled`
- `frame-group`
- `group-detail-view`
- `group-detail-title`
- `group-detail-form`
- `group-name`
- `group-config`
- `group-frames-note`
- `frames-detail-actions`
- `frames-detail-save`
- `frames-detail-back`
- `tab-groups`
- `tab-menu-btn`
- `tab-menu-list`
- `tab-group-frame`
- `tab-group-all-frames`
- `tab-group-system`
- `middle-section`
- `setup-card-empty`
- `setup-card-filter`
- `setup-card-filter-line`
- `setup-card-filter-step`

### Classes in the markup

- `info-group`
- `group-separator`
- `tab-btn`
- `tab-content`
- `task-toast`
- `splash-logo`
- `setup-card`
- `setup-card-title`
- `setup-card-line`
- `setup-card-steps`
- `setup-card-path`
- `fullscreen-btn`
- `setting-hint`
- `edit-default-config`
- `tab-group`
- `tab-group-heading`
- `tab-menu-btn`
- `tab-menu-list`
- `tab-menu-group`
- `tab-menu-current`

### Shared control classes

- `btn`
- `btn-primary`
- `btn-secondary`
- `close-btn`
- `toggle-switch`
- `slider`
- `select-input`
- `number-input`
- `modal-content`

### Data attributes

- `data-config-id`
- `data-config-name`
- `data-tab`

### Body classes

- `photo-changed`
- `cursor-idle`

### State classes

- `has-setup-card`
- `setup-card-in`
- `setup-card-swap-in`
- `setup-card-out`
- `setup-card-leave`
- `rate-limit-toast`
- `app-toast`
- `active`
- `show`
- `frame-health`
- `frame-health-ok`
- `frame-health-stale`
- `frame-health-asleep`

### CSS custom properties

- `--progress`
- `--card-glide`
- `--card-fade-in`
- `--card-fade-in-delay`
- `--card-swap-out`
- `--card-leave`

### Keyframes

- `fadeIn`
- `slideInLeft`
- `slideInRight`
- `zoomInTransition`
- `zoomIn`

<!-- theme-contract:end -->
