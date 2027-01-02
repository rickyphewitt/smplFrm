# Architecture

## Overview
smplFrm is a Django application that serves a digital photo frame UI. It uses Celery for background tasks, Redis for caching, and SQLite for persistence.

## Directory Structure
```
src/smplfrm/accounts/   # Own Django app that holds the user model (accounts.User), from its first migration
src/smplfrm/smplfrm/
  models/          # Django models (Config, Image, Task, Frame, FrameGroup, FrameStatus, FrameState, LoginSession, etc.);
                   # a frame's current state is its newest live FrameState row
  services/        # Core business logic (ImageService, CacheService, SessionService, UserService, SetupService, etc.);
                   # services/exceptions.py is the base for service errors
  middleware/      # Request middleware (frame from its cookie, display status log)
  views/           # Django views and DRF viewsets
    api/v1/        # REST API endpoints
    serializers/   # DRF serializers
  plugins/         # Plugin system (self-contained feature modules)
    base.py        # BasePlugin class
    spotify/       # Spotify now-playing plugin
    weather/       # Weather data plugin
  themes/          # Theme registry (named stylesheets, selected per config)
    base.py        # Theme class
    gallery.py     # Gallery theme declaration (the default)
    contract.py    # Theme DOM contract: the hook list, published as docs/Themes.md
  presets/         # Config preset JSON files
  tasks/           # Core Celery tasks (non-plugin)
  management/      # manage.py commands (wait_for_migrations, make_setup_code, reset_password)
  scheduler.py     # Celery beat scheduler that writes the beat heartbeat
  session_access.py  # Login sessions on the wire: cookie authentication, the CSRF and Origin check, the 401 answers
  setup_access.py  # First-run setup on the wire: the signed setup cookie, who may take part, the call limits
  login_lock.py    # Counts wrong passwords per user name and locks a name (shared with the password change)
  secret_key.py    # The install's own secret key, made on first start and kept in the db folder
  route_manifest.py  # Access manifest: every route and method with the access level it
                   # should need. Separate from the API contract manifest in ai/api-standards.md
  templates/       # Django HTML templates
  static/          # JS, CSS, and static assets
    css/           # base.css (structural, theme-neutral) plus one file per theme
    icons/         # Vendored icon font subset with license file
    fonts/         # Vendored theme font faces (woff2) with OFL licenses
  tests/           # Test suite mirroring source structure
    models/
    services/
    plugins/       # Plugin tests (spotify/, weather/)
    themes/        # Theme registry tests, contract fixture theme, contract snapshot
    views/
    tasks/
    docker/        # Contract tests for docker/images scripts
    access/        # Report-only checks of the access manifest against the real URL conf
    session_client.py  # Browser-like test client for the session routes (CSRF enforced); fixtures live in src/smplfrm/conftest.py
```

## Login Sessions
- `POST /api/v1/login`, `POST /api/v1/logout`, `GET /api/v1/sessions` and `DELETE /api/v1/sessions/{id}` are the only routes that read the session cookie. Every other route ignores it and answers as before
- A session is a `LoginSession` row. The browser holds a random value in the HttpOnly cookie `smplfrm_session`; the row holds only its SHA-256 hash. The row's public id (`external_id`) is a different value, so the list never shows a credential
- A session ends after 7 days unused or at `expires_at`, 30 days after login, whichever comes first; use never moves `expires_at`. The cookie is set once, at login, and lives until `expires_at`. A user holds at most 20 live sessions, and a login over the cap deletes the least recently used one. `SessionService` holds these rules and the numbers; `clear_expired_sessions` is the daily job that deletes ended rows
- `session_access.py` holds what the four routes share: `LoginSessionAuthentication` finds the caller, `SessionRequired` gives the 401 (`setup_required` while no active user who may administer has a usable password, else `authentication_required`), `CsrfChecked` checks the `X-CSRFToken` header against the `smplfrm_csrf` cookie and a browser's `Origin` header against `SMPL_FRM_ORIGIN` (built in `settings.py` from `SMPL_FRM_PROTOCOL`, `SMPL_FRM_HOST` and `SMPL_FRM_EXTERNAL_PORT`), and `SessionRouteMixin` sets the answer headers
- Tests for these routes use `SessionClient` (`tests/session_client.py`), which enforces CSRF like a browser. Django's and DRF's own test clients skip the CSRF check unless asked

## Users
- The user model is `accounts.User` (`AUTH_USER_MODEL`). It lives in its own app because Django ties the user table to the model, so the model has to exist from the first migration that points at it. It extends `ModelBase` and `AbstractUser`: it has a unique 16-character `external_id`, which is the only user id the API shows, and the user name is the email address. What a user may do comes from Django's own groups and permissions: a user is in groups and a group holds permissions. Administering smplFrm is the custom permission `administer`, declared in the `Meta` of the user model and checked with `user.has_perm("accounts.administer")` (`UserService.is_admin`, `AdminRequired`). The group `admin` holds it and is made, with the permission, at setup step 2. A user who is switched off is no administrator, because `has_perm` is false for them. No superuser flag is used. Nothing here is a role resource: there is no roles route
- `UserService` is the one place that reads users: by public id (`read`), who may log in (`can_log_in`), whether an administrator can log in (`admin_exists`), the password check (`check_credentials`), the rules for a new password and for a user name, and making the first administrator. `SessionService` and the views go through it
- `GET /api/v1/users` (administrators only) and `GET /api/v1/users/{id}` (your own, or any for an administrator) share one serializer with the answer that makes the first user. A user shows the user name and `groups`, the names of the groups the user is in. A password is a resource of its own and is never read
- The Django admin site is not installed and has no route

## First-run Setup
- Setup is four calls and only the last makes a session: `POST /api/v1/setups` trades the setup code for the setup cookie, `POST /api/v1/users` makes the first account (an administrator with no password yet), `PUT /api/v1/passwords/{id}` sets its password and closes setup, and `POST /api/v1/login` logs in. Setup is open while no active user who may administer has a usable password; once one has, `POST /setups` and `POST /users` answer 403
- The setup code is made by `manage.py make_setup_code`, which `docker/images/entrypoint.sh` runs once per start of the `web` role and of the all-in-one container, after `migrate` and before Gunicorn. It is printed once to the log. Only its hash is stored (`SetupCode`), so every Gunicorn worker accepts it. It works until setup is finished or the next start makes a new one
- Everything about a setup that is under way is one `SetupCode` row: the hash of the code, the count of wrong codes with the lock, the account step 2 made (`pending_user`) and the calls used. The cookie `smplfrm_setup` is signed with `django.core.signing` (30 minutes) and holds only the row's public id; nothing about the cookie is stored. It is not a login: it opens only `POST /users` and the setup case of `PUT /passwords/{id}`, at most 10 calls for the whole setup; entering the right setup code again starts that count over, and a wrong code does not. A cookie that is missing, unsigned, altered or older than 30 minutes counts as no cookie (`PUT /passwords/{id}` answers 401). A cookie that is still good but whose setup is over (another browser finished it, or the server started again) opens nothing, and that same `PUT` answers 403. `setup_access.py` holds the checks
- Wrong setup codes are counted on the `SetupCode` row, in the database and not in the cache, by single SQL statements, so every worker agrees and a cache flush does not end a lock: 5 within 15 minutes of the first lock setup for 15 minutes from the fifth. Making a new setup code (every start of the `web` role) makes a new row, so a start ends a lock and every setup cookie; whoever can restart the container can read the new code anyway. The login lock (`login_lock.py`) and the login bucket (`LoginBucketThrottle`) live in the cache and fail closed: a cache error answers 503
- The last setup step is `SetupService.complete`: it sets the password, deletes the setup row (which ends every cookie), and approves the frame of the browser that did setup through `FrameService.approve`, in one step. Of two browsers that set up at once the first to set a password wins. The upgrade migration (`0025`) uses the same row and drops the cached copy of each frame it changes, so a frame that was reading photos keeps reading them
- `manage.py reset_password <username>` sets a password from the host (`UserService.reset_password`), ends that user's sessions and lifts the lock on the name. A logged-in change is `UserService.change_password`. Views keep the protocol checks and the cookies; the steps live in the services
- Each of these events writes one INFO line with the user's public id (`user=unknown` when there is no account) and no email, code, password or hash: a login lock started, a setup code lock started, setup finished, a password changed, a password reset from the host. A failed login is not logged

## Settings Window Login
- `static/settingsAccess.js` holds the login screen, the three setup steps, the Log out button and the Account tab (name and groups, change password, the sessions list with an inline confirm before a session ends). Each tap on the settings icon asks `GET /api/v1/sessions` once (the probe) while the page holds no session, and shows the login form, the setup steps or the settings from the answer. The page keeps the session only in a variable; the cookie is the real login and is never read by JavaScript (only `smplfrm_csrf` is)
- While a login or setup screen shows, the settings panels carry the `hidden` attribute, so the focus trap in `main.js` and screen readers skip them. `base.css` has the `[hidden]` rules that keep their own `display` values from overriding it
- `static/sessionEnd.js` is the one place that decides, from the status and the error code of a failed answer, that the login ended (401 `authentication_required` or `setup_required`, or 403 `forbidden` on a route that is not one of the account routes) or that the browser is not approved as a frame (401 `frame_not_paired` or `frame_blocked`). `fetchJsonApi` and `taskPollFetch` call it; the window registers the handlers. A 403 `csrf_failed`, a 401 with another code and a 403 on an account route never end the login
- The frame page (`IndexView`) sets the `smplfrm_csrf` cookie with `ensure_csrf_cookie`, and every 401 of a protected route does too, so the cookie exists before the first write whatever the browser lost
- `resilientFetch` copies the `smplfrm_csrf` cookie into `X-CSRFToken` on every write, reading it on each call because login changes it. A call made with `retry: false` makes one try: login, the setup calls, the password change and the probe use it, so a 429 comes back at once with `retryAfter` on the `JsonApiError` and no rate-limit toast
- Errors on these forms use the `form` channel of `uiErrors.js` with a `region`: a line under the form's fields that stays until the next submit or a field change. Every call site of the screens has a row in the table at the top of `uiErrors.js`
- `liveSettings.js` shows the "Settings changed elsewhere" notice only while the page holds a session, so it never sits over a login or setup screen

## Plugin System
Plugins are self-contained modules under `plugins/`. Each plugin:
- Extends `BasePlugin` from `plugins/base.py`
- Declares `name` and `description`
- Optionally provides Celery tasks via `get_tasks()` and beat schedules via `get_beat_schedule()`
- Registers in `PLUGIN_REGISTRY` in `plugins/__init__.py`
- Has its own tests under `tests/plugins/{name}/`

Core code (`celery.py`, `tasks/`) never directly imports plugin internals. The registry handles task autodiscovery and beat schedule merging.

### Adding a new plugin
1. Create `plugins/{name}/` directory with `__init__.py`, `{name}.py`
2. Extend `BasePlugin`, set `name` and `description`
3. Add tasks in `plugins/{name}/tasks.py` if needed
4. Add class to `PLUGIN_REGISTRY` in `plugins/__init__.py`
5. Add tests under `tests/plugins/{name}/`

## Config System
- `Config` model stores user-facing settings (display, images, cache, enabled plugins)
- Preset JSON files in `presets/` define system-managed configurations synced on startup
- `ConfigService` manages CRUD, preset sync, and copy-on-write for system-managed configs
- Environment variables seed the initial config on first creation only
- `Config.library_filter` links a config's filter and `Config.library_filter_enabled` is its filtering switch; the filter applies only when both are set, otherwise every photo is shown. The switch never unlinks the filter. The old filtering-switch route and a filter's "active" flag read and write these two fields on the active config
- `FrameSettingsResolver.for_frame(frame)` is the single place that decides which config a frame shows: its `FrameGroup`'s config, else the active config; every display path (frame page, image list, image binary, image metadata, preload, frame health) asks it instead of calling `ConfigService.load_config()`. A caller with no frame gets the active config. Plugins know nothing about frames or configs: `BasePlugin.is_enabled()` means only that the plugin is switched on for the install. Each plugin route first calls `plugin_enabled_for(request, name)` (`views/api/plugins/v1/enabled.py`), which resolves `request.frame` here and checks the config's `plugins`, and answers its usual not-configured response when it is off. Plugin settings stay one row for the whole install. A background job (preload, `cache_images`) runs with no request, so the request records the external id of the asking frame's config and the job resolves it with `for_config_id`. `settings_version(frame)` fingerprints what the frame page bakes in (resolved config id and `updated`, group, flags, app version) and is worked out on read, never stored. `image_cache_timeout` and `force_date_from_path` stay install-wide and read the active config

## Theme System
- A theme is a named stylesheet selected per config; themes have no database row and no migration
- Application identity (brand mark, favicon set, apple-touch-icon, android-chrome icons, web manifest, wordmark lockup) is application-level and out of a theme's reach: themes own CSS tokens, stylesheet, fonts, and their small Python surface, and `Theme` has no `mark_src`, `favicon_src`, `wordmark_src`, or equivalent attribute
- `smplfrm/themes/__init__.py` holds the registry: `THEME_REGISTRY`, `DEFAULT_THEME_ID`, `get_all_themes()`, `get_theme_map()`, `resolve(theme_id)`, mirroring the shape of `PLUGIN_REGISTRY`
- `resolve(theme_id)` is the single resolution point: it returns the default theme and logs a warning for any unknown, empty, or null id, so a config that names a deleted theme still renders instead of breaking the page; a data migration then rewrites the stored id so it stays valid (see Retiring a theme)
- `Config.theme` is a plain `CharField`, validated in `ConfigSerializer` against the registry rather than via model-level `choices`, so adding a theme never requires a migration
- `GET /api/v1/themes` is a read-only, code-generated JSON:API collection (`id`, `label`, `description`); the `stylesheet` path is never serialized to a client. The frame itself never requests this endpoint — the active theme is resolved server-side in `IndexView` and arrives with the rendered page
- The template loads two stylesheets in order: `static/css/base.css` (structural, theme-neutral) and the active theme's stylesheet (colors, type, radii, shadows)
- The Display tab's Theme control (`#setting-theme`) is populated from the themes endpoint on modal open, in parallel with the config load; the stored value is applied only once options exist, regardless of which request settles first
- `main.js` never branches on the active theme. Rendering the themes list into a `<select>` is the only place theme data reaches JavaScript

### The theme contract
The hooks that stay stable for a theme (ids, classes, shared control classes, `data-*` attributes, body classes, state classes, custom properties, keyframes) are listed once in `smplfrm/themes/contract.py` and published in `docs/Themes.md`. `tests/views/test_index_dom_contract.py` renders the page once per registered theme and once for a test-only fixture theme (`tests/themes/fixture_theme.py`), checks every hook, checks that the docs section matches the list, and fails when a hook in `tests/themes/theme_contract_snapshot.json` is removed or renamed. Listed hooks are stable for 1.x: add freely, remove or rename only in 2.0. Other settings-screen markup and nesting may change in any 1.x release, so themes style controls by their listed class, not their position. After editing the list, regenerate the docs section with `uv run python -m smplfrm.themes.contract` from `src/smplfrm`.

Every theme must satisfy, and review enforces (rules 1 and 3 are also checked by tests: a `:focus-visible` rule and a `prefers-reduced-motion: reduce` block in each stylesheet; rule 7 by a test that no theme id appears in `static/*.js`):
1. A visible focus indicator on every interactive element, including controls whose native input is visually replaced (the toggle switches need an explicit `input:focus-visible + .slider` rule)
2. WCAG AA contrast for all text, including over a white photograph for anything drawn on the frame
3. A `prefers-reduced-motion: reduce` block that stops decorative motion, while leaving user-configured slideshow transitions alone
4. A layout that holds under 768px: either an explicit `@media` block, or a documented reliance on the fluid scaffolding in base.css (the percentage widths and centred fixed bars)
5. Consumption of `--progress` (set by `main.js` as a 0 to 1 number on `#progress-bar`), or deliberate omission of a progress indicator
6. One accent hue and one corner-radius scale
7. No theme-dependent JavaScript

### Hooks available to themes
The theme-neutral signals `main.js` and `base.css` give every theme (`--progress`, `body.photo-changed`, `body.cursor-idle`, the corner toasts, the setup cards) are described in "Signals from the page" in `docs/Themes.md`, and the full hook list is generated there from `smplfrm/themes/contract.py`. `docs/Themes.md` wins if it and this file disagree.

### Theme fonts
Each theme owns its typefaces (the icon font is shared). Faces are vendored from pinned `@fontsource/*` npm packages by `make vendor-assets`, which copies the Latin `woff2` files listed in `FONT_FACES` in `scripts/vendor_assets.sh`, plus each family's OFL license, into `static/fonts/<family>/`. The theme stylesheet declares its own `@font-face` rules with `font-display: swap`. Faces needed before first paint go in the theme's `preload_fonts`, which the template emits as `<link rel="preload" as="font" crossorigin>` ahead of the stylesheets.

### Adding a theme
1. Add a CSS file under `static/css/` with the theme's colors, type, radii, and shadows, styled against the shared markup in `templates/index.html` (the element ids, classes, and `data-*` hooks `main.js` reads; a theme never changes the template)
2. Add a `Theme` subclass under `smplfrm/themes/` declaring `id`, `label`, `description`, and `stylesheet`, plus `preload_fonts` if it uses webfonts
3. Add the class to `THEME_REGISTRY` in `smplfrm/themes/__init__.py`
4. If the theme uses webfonts, add its faces to `FONT_FACES` in `scripts/vendor_assets.sh`, pin the `@fontsource/*` package in `package.json`, and run `make vendor-assets`
5. Add a row to the theme table in this document
6. Add a row to the Available themes table in `docs/Settings.md`, including where the theme puts the settings icon (`#logo-icon`): each theme positions it, and users need to know where to find it

No migration, no template change, no JavaScript change, and no API change: the theme appears in `GET /api/v1/themes` and the Display tab dropdown because both are generated from the registry.

### Retiring a theme
Delete its CSS file and its registry entry, and remove any faces only it uses from `FONT_FACES` and `static/fonts/`. Configs still storing that theme's id resolve to the default theme through `resolve()`'s fallback, with a logged warning, rather than rendering unstyled. Add a data migration that rewrites the retired id to the default, with a no-op reverse, so `GET /api/v1/configs` never returns an id `GET /api/v1/themes` does not list and a client sending a config back unchanged is not refused (`0017_retire_classic_theme` is the example). Keep the `resolve()` fallback: it still covers a database restored from an older backup and ids no migration knew about.

| Theme id | Label | Status |
|----------|-------|--------|
| `gallery` | Gallery | Default |

## API Conventions
- REST API under `/api/v1/` (the Docker probes `/health` and `/ready` sit at the root)
- PUT for all updates (no PATCH)
- Plugin APIs under `/api/v1/plugins/{name}/`
- Pagination: 5 per page for list endpoints
