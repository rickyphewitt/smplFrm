import {
  resilientFetch,
  taskPollFetch,
  parseRetryAfter,
} from './resilientFetch.js';
import {
  fetchJsonApi,
  JsonApiError,
  unwrapResource,
  unwrapResourceList,
  buildResourceDocument,
  formatWeatherTemp,
} from './jsonApiClient.js';
import {
  clearViewPlaceholder,
  ERROR_PLACEHOLDER_CLASS,
  installGlobalRejectionHandler,
  reportError,
} from './uiErrors.js';
import { initFullscreenButton, initKeepAwake } from './keepAwake.js';
import { displayStatusHeaders, initDisplayStatus } from './displayStatus.js';
import { startLiveSettings } from './liveSettings.js';
import { buildRevealButton, initSettingsAccess } from './settingsAccess.js';

const IMAGE_ID_ATTR = 'image-id';
const CLOCK_REFRESH_MS = 1000;
const SPOTIFY_REFRESH_MS = 5000;
// Weather cadence. get_for_display() selects the 15-minute sample for the
// quarter hour that has just elapsed, so the API serves a reading under 15
// minutes old and keeps serving one from the cached series between the
// backend's 1800s refresh beats. A 5-minute poll adds at most five minutes of
// screen lag on top of that and bounds recovery from the degraded indicator to
// the same five minutes. That is 12 attempts per hour per frame: one request
// each, or up to four while the endpoint is rate limited and resilientFetch
// retries internally. Doubles as the abort deadline for a single attempt,
// which is far longer than any retry chain a healthy backend produces.
export const WEATHER_REFRESH_MS = 300000;

// A built-in preset is named "smplFrm" or starts with "smplFrm " (Info, Media,
// Minimal). The server treats these configs as read-only.
export function isPresetName(name) {
  return name === 'smplFrm' || name.startsWith('smplFrm ');
}
const IMAGE_QUEUE_LOW_WATER = 2;

const imageContainer = document.getElementById('image-container');
const progressBar = document.getElementById('progress-bar');
const config = window.SMPL_CONFIG;

/**
 * Reads the active config's plugin list from the page's JSON data element.
 * Without the element the list on window.SMPL_CONFIG is kept.
 */
function readPluginList() {
  const element = document.getElementById('smpl-plugins');
  return element ? JSON.parse(element.textContent) : config.plugins;
}

config.plugins = readPluginList();

/**
 * Browser-local queue of image objects for continuous display.
 * Each entry contains { id: string, ...attributes }.
 * @type {Array<{id: string, name: string, [key: string]: any}>}
 */
let imageQueue = [];

/**
 * Current page number for paginated image fetching (1-indexed).
 * @type {number}
 */
let currentPage = 1;

/**
 * Total pages available from the last successful fetch, or null if unknown.
 * Used to wrap pagination back to page 1 when exhausted.
 * @type {number|null}
 */
let totalPages = null;

/**
 * The live settings check (liveSettings.js), or null when the page has no
 * frame id (registration was throttled).
 */
let liveSettings = null;

/** Closes the settings window; set by initSettingsModal(). */
let closeSettingsWindow = () => {};

/** Login and setup (settingsAccess.js); set by initSettingsModal(). */
let settingsAccess = null;

/**
 * The config the settings form edits, chosen in the config picker. Each
 * time the window opens it starts as the config this frame shows
 * (data-config-id). Picking another config links nothing: the frame keeps
 * showing its own config, and only Make default or a frame group changes
 * that.
 */
let pickedConfigId = null;

/**
 * Counts form loads. A load whose number is no longer the latest drops its
 * answer, so two quick picks can never fill the form with one config while
 * the picker names another.
 */
let pickToken = 0;

/** True while the form waits for a config; the picker stays off till then. */
let formLoading = false;

/** Tabs whose settings do not belong to one config hide the picker. */
const CONFIG_PICKER_HIDDEN_TABS = [
  'presets',
  'frames',
  'groups',
  'tasks',
  'account',
  'about',
];

/**
 * shortcut: a collection longer than this many pages is cut off by
 * readAllPages. The server keeps at most 10 configs (2 pages), so the cap
 * only guards the config list against a broken next link. Frame groups have
 * no limit, so an install with more than 100 groups would not see the rest
 * in the Frames tab; raise the cap or page the group lists if that happens.
 */
const READ_ALL_MAX_PAGES = 20;

/**
 * Reads every page of a collection, in the order the API gives them.
 *
 * @param {string} collection - the route, such as 'configs'
 * @returns {Promise<object[]>} the resources of every page
 */
async function readAllPages(collection) {
  const resources = [];
  for (let page = 1; page <= READ_ALL_MAX_PAGES; page += 1) {
    const { resources: found, links } = unwrapResourceList(
      await fetchJsonApi(buildApiUrl(`${collection}?page[number]=${page}`)),
    );
    resources.push(...found);
    if (!links?.next || found.length === 0) break;
  }
  return resources;
}

/** @returns {string} id of the config the settings form edits */
export function editedConfigId() {
  return (
    pickedConfigId || document.getElementById('settings-modal').dataset.configId
  );
}

/**
 * Fills the config picker with every config, the edited one selected.
 * On a failed read the picker is disabled and the form keeps editing the
 * config it has.
 */
export async function loadConfigPicker() {
  const modal = document.getElementById('settings-modal');
  // A page without the picker (or a window torn down while the list was
  // loading) has nothing to fill.
  if (!document.getElementById('setting-config-picker')) return;
  try {
    const configs = await readAllPages('configs');
    // This frame's config first, the default config second, the rest in
    // the order the API gives them (sort keeps equal ranks in order).
    const rank = (config) => {
      if (config.id === modal.dataset.configId) return 0;
      if (config.attributes?.is_active) return 1;
      return 2;
    };
    configs.sort((a, b) => rank(a) - rank(b));
    const picker = document.getElementById('setting-config-picker');
    if (!picker) return;
    picker.replaceChildren(
      ...configs.map((config) => {
        const option = document.createElement('option');
        option.value = config.id;
        const marks = [];
        if (config.id === modal.dataset.configId) marks.push('this frame');
        if (config.attributes?.is_active) marks.push('default');
        const name = config.attributes?.name || config.id;
        option.textContent = marks.length
          ? `${name} (${marks.join(', ')})`
          : name;
        return option;
      }),
    );
    // The picked config was deleted (on the Presets tab, or elsewhere):
    // go back to this frame's config and load it.
    const pickedGone =
      pickedConfigId !== null &&
      !configs.some((config) => config.id === pickedConfigId);
    if (pickedGone) pickedConfigId = null;
    picker.value = editedConfigId();
    picker.disabled = formLoading;
    if (pickedGone) await loadConfig();
  } catch (error) {
    const picker = document.getElementById('setting-config-picker');
    if (picker) picker.disabled = true;
    reportError(error, {
      channel: 'silent',
      fallback: 'Config list failed.',
    });
  }
}

/**
 * Settings every frame reads from the default config (the one marked
 * is_active), whatever config it shows. They can be changed only while the
 * default config is edited.
 */
const DEFAULT_ONLY_FIELDS = [
  'setting-cache-timeout',
  'setting-force-date-path',
];
export const DEFAULT_ONLY_TITLE =
  'Set by the default config. Pick the default config to change it.';

/** Id of the default config, as last read; null until read. */
let defaultConfigId = null;

/**
 * Reads the default config. The configs list puts it first.
 *
 * @returns {Promise<object|null>} the configs resource, or null
 */
async function readDefaultConfig() {
  const { resources } = unwrapResourceList(
    await fetchJsonApi(buildApiUrl('configs?page[number]=1')),
  );
  const found = resources.find((r) => r.attributes?.is_active) || null;
  if (found) defaultConfigId = found.id;
  return found;
}

/**
 * Shows the default-only settings as the default config has them, greyed
 * out with a hint line, while another config is edited.
 *
 * @param {boolean} editingDefault - whether the form edits the default config
 * @param {object|null} defaults - the default config's attributes
 */
function lockDefaultOnlyFields(editingDefault, defaults) {
  if (!editingDefault) {
    // With no default config to read, the fields show nothing rather than
    // the edited config's own values under "Set by the default config".
    document.getElementById('setting-cache-timeout').value = defaults
      ? defaults.image_cache_timeout
      : '';
    document.getElementById('setting-force-date-path').checked = defaults
      ? defaults.force_date_from_path
      : false;
  }
  DEFAULT_ONLY_FIELDS.forEach((id) => {
    const input = document.getElementById(id);
    if (!input) return;
    input.disabled = !editingDefault;
    // The checkbox is hidden under its slider, so the tooltip sits on the
    // control around the input, which is what the pointer reaches. Touch
    // screens show no tooltip, so a hint line says the same thing.
    const control = input.parentElement;
    if (editingDefault) {
      control.removeAttribute('title');
    } else {
      control.title = DEFAULT_ONLY_TITLE;
    }
    const hint = document.getElementById(`${id}-hint`);
    if (hint) {
      hint.hidden = editingDefault;
      const unavailable = hint.querySelector('.setting-hint-unavailable');
      if (unavailable) unavailable.hidden = editingDefault || !!defaults;
    }
  });
}

/** Switches the picker to the default config. */
async function editDefaultConfig() {
  if (!defaultConfigId) await readDefaultConfig();
  if (!defaultConfigId) return;
  const picker = document.getElementById('setting-config-picker');
  if (picker) picker.value = defaultConfigId;
  await pickConfig(defaultConfigId);
}

/** Shows the config picker only on tabs that edit one config. */
function showConfigPickerFor(tabName) {
  document.getElementById('config-picker-item').style.display =
    CONFIG_PICKER_HIDDEN_TABS.includes(tabName) ? 'none' : '';
}

/**
 * Switches the form to the config chosen in the picker and reloads the
 * open tab from it. Edits not yet saved are dropped.
 */
async function pickConfig(configId) {
  pickedConfigId = configId;
  await loadConfig();
  // A later pick took over; it reloads the open tab itself.
  if (pickedConfigId !== configId) return;
  const tabName = document.querySelector('.tab-btn.active')?.dataset.tab;
  if (tabName === 'plugins') await loadPlugins(pluginPage);
  if (tabName === 'filters') {
    await loadFilterSettings();
    await loadFilters(1);
  }
}

/**
 * This frame's device traits read from the API at load. touch_enabled
 * changes no behaviour yet; it is kept for the touch features that will
 * read it. On until the read answers, like a new frame.
 */
export const frameTraits = { touchEnabled: true };

/**
 * Reads this frame's touch_enabled flag from its frames record.
 *
 * @param {string} frameId - the page's data-frame-id
 */
export async function loadFrameTraits(frameId) {
  try {
    const frame = unwrapResource(
      await fetchJsonApi(buildApiUrl(`frames/${encodeURIComponent(frameId)}`)),
    );
    if (frame?.attributes) {
      frameTraits.touchEnabled = frame.attributes.touch_enabled !== false;
    }
  } catch {
    // Keep the default; nothing uses the flag yet.
  }
}

/**
 * Reads this frame's settings_version from its newest frame state.
 *
 * @param {string} frameId - the page's data-frame-id
 * @returns {Promise<string|null|undefined>} the version; null when the
 *   frame has no states (it was removed); undefined when the read failed
 */
export async function readSettingsVersion(frameId) {
  try {
    const { resources } = unwrapResourceList(
      await fetchJsonApi(
        buildApiUrl(
          `frame_states?filter[frame]=${encodeURIComponent(frameId)}`,
        ),
      ),
    );
    if (resources.length === 0) return null;
    return resources[0].attributes?.settings_version ?? undefined;
  } catch {
    return undefined;
  }
}

/**
 * Starts the live settings check and reads the frame's traits. A page
 * without a frame id has no frame to ask about, so it does neither.
 */
export function initFrameLink() {
  const frameId = document.body.dataset.frameId;
  if (!frameId) return;
  liveSettings = startLiveSettings({
    readVersion: () => readSettingsVersion(frameId),
    modal: document.getElementById('settings-modal'),
    closeWindow: () => closeSettingsWindow(),
    hasSession: () => settingsAccess?.hasSession() === true,
  });
  loadFrameTraits(frameId);
}

export function getWindowDimensions() {
  return {
    width: window.innerWidth,
    height: window.innerHeight,
  };
}

/**
 * Replaces an element's content with an icon glyph followed by text.
 *
 * Builds the icon as a real `<i>` element and the text as a text node rather
 * than interpolating into `innerHTML`, so dynamic text (a formatted date, a
 * temperature string) is never parsed as markup regardless of its contents.
 *
 * @param {Element} element - The element to replace the contents of
 * @param {string} iconClass - Iconoir class, e.g. 'iconoir-camera'
 * @param {string} [text] - Text to render after the icon; omitted when falsy
 */
export function setIconText(element, iconClass, text) {
  const icon = document.createElement('i');
  icon.className = iconClass;
  if (text) {
    element.replaceChildren(icon, document.createTextNode(` ${text}`));
  } else {
    element.replaceChildren(icon);
  }
}

export function buildApiUrl(endpoint) {
  return `${config.host}:${config.port}/api/v1/${endpoint}`;
}

/** Body class replayed on every photo change; a styling hook for themes. */
export const PHOTO_CHANGED_CLASS = 'photo-changed';

/**
 * Replays the `photo-changed` class on `<body>` so a theme can animate the
 * frame overlay each time a new photo is shown, e.g.
 * `body.photo-changed #bottom-bar { animation: ... }`.
 *
 * CSS restarts an animation only when its selector stops and starts
 * matching, so the class is removed, a reflow is forced, and the class is
 * added back. The same hook fires for every theme; a theme that ignores the
 * class sees no change.
 */
export function markPhotoChanged() {
  const { body } = document;
  body.classList.remove(PHOTO_CHANGED_CLASS);
  void body.offsetWidth;
  body.classList.add(PHOTO_CHANGED_CLASS);
}

/** Body class set once the pointer has been still for CURSOR_IDLE_MS. */
export const CURSOR_IDLE_CLASS = 'cursor-idle';
export const CURSOR_IDLE_MS = 30000;

/**
 * Hides the mouse cursor once the pointer has been still for
 * CURSOR_IDLE_MS, so a mouse left over the frame does not sit on the photo.
 * Any movement or press shows it again and restarts the countdown, and so
 * does a click, which also covers opening the settings panel from the
 * keyboard. The cursor is never hidden while the settings panel is open.
 *
 * Only the `cursor-idle` class on `<body>` is toggled; base.css turns it
 * into `cursor: none`, so every theme gets the same behaviour.
 *
 * Returns a function that removes the listeners and the pending timer and
 * shows the cursor again.
 */
export function initIdleCursor() {
  const { body } = document;
  const events = ['pointermove', 'pointerdown', 'click'];
  let timer;

  const hide = () => {
    const modal = document.getElementById('settings-modal');
    if (modal && modal.classList.contains('open')) {
      timer = setTimeout(hide, CURSOR_IDLE_MS);
      return;
    }
    body.classList.add(CURSOR_IDLE_CLASS);
  };

  const wake = () => {
    body.classList.remove(CURSOR_IDLE_CLASS);
    clearTimeout(timer);
    timer = setTimeout(hide, CURSOR_IDLE_MS);
  };

  events.forEach((type) =>
    document.addEventListener(type, wake, { passive: true }),
  );
  wake();

  return () => {
    clearTimeout(timer);
    events.forEach((type) => document.removeEventListener(type, wake));
    body.classList.remove(CURSOR_IDLE_CLASS);
  };
}

export function startProgress() {
  let width = 100;
  const interval = setInterval(() => {
    width -= 1;
    if (width <= 0) {
      clearInterval(interval);
      width = 0;
    }
    progressBar.style.setProperty('--progress', width / 100);
  }, config.refreshInterval / 100);
}

export async function getNextImage() {
  // Check if queue needs refilling
  if (imageQueue.length <= IMAGE_QUEUE_LOW_WATER) {
    await refillQueue();
  }

  // Return next image from queue, or null if empty
  if (imageQueue.length > 0) {
    return imageQueue.shift();
  }

  return null;
}

async function refillQueue() {
  try {
    // Wrap to page 1 if we've exceeded known total pages
    if (totalPages !== null && currentPage > totalPages) {
      currentPage = 1;
    }

    // Fetch next page of images with display_priority sort
    const url = buildApiUrl(
      `images?sort=display_priority&page[number]=${currentPage}`,
    );
    const response = await fetchJsonApi(url, {
      headers: displayStatusHeaders(url),
    });

    const { resources, meta } = unwrapResourceList(response);

    await updateSetupCards(meta);

    // Update total pages from response
    if (meta?.pagination?.pages) {
      totalPages = meta.pagination.pages;
    }

    if (resources.length === 0) {
      // No more images - reset to first page
      currentPage = 1;
      return;
    }

    // Extract new image IDs not already in queue
    const newImages = resources
      .map((r) => ({ id: r.id, ...r.attributes }))
      .filter((img) => !imageQueue.find((q) => q.id === img.id));

    if (newImages.length === 0) {
      // All images already queued - advance or wrap to beginning
      if (currentPage >= totalPages) {
        currentPage = 1;
      } else {
        currentPage++;
      }
      return;
    }

    // Append new images to queue
    imageQueue.push(...newImages);

    // Request best-effort preload for newly appended images
    const imageIds = newImages.map((img) => img.id);
    if (imageIds.length > 0) {
      const { width, height } = getWindowDimensions();
      await requestPreload(imageIds, width, height);
    }

    // Advance to next page, wrapping to 1 if we've reached the end
    if (currentPage >= totalPages) {
      currentPage = 1;
    } else {
      currentPage++;
    }
  } catch (error) {
    // On fetch failure, keep existing queue and retry on next refill attempt
    // If 404 (invalid page), reset to page 1
    if (error?.status === 404) {
      currentPage = 1;
    }
    reportError(error, {
      channel: 'silent',
      fallback: 'Image queue refill failed, will retry.',
    });
  }
}

/** Class on #middle-section while a setup card shows; glides the logo up. */
const SETUP_CARD_CLASS = 'has-setup-card';

/**
 * Card motion classes. base.css holds their animations and timings; main.js
 * only adds and removes them.
 */
const CARD_IN_CLASS = 'setup-card-in'; // first card, while the logo glides
const CARD_SWAP_IN_CLASS = 'setup-card-swap-in'; // the next card of a switch
const CARD_OUT_CLASS = 'setup-card-out'; // the old card of a switch
const CARD_LEAVE_CLASS = 'setup-card-leave'; // the card, as photos arrive
const CARD_MOTION_CLASSES = [
  CARD_IN_CLASS,
  CARD_SWAP_IN_CLASS,
  CARD_OUT_CLASS,
  CARD_LEAVE_CLASS,
];

/** Margin past the CSS length before the fallback timer stops waiting. */
const ANIMATION_END_MARGIN_MS = 100;

/** The card the latest update wants, shown when a running fade-out ends. */
let wantedCard = null;
/** True while a card fades out, so two cards never show at once. */
let cardFadingOut = false;

/**
 * Shows a setup card in place of the splash logo when there is no photo to
 * show, and hides it once there is one. With 0 visible images the filter
 * of the config this frame shows picks the card: none means the library is
 * empty; a filter shows the filter card, which also covers an empty folder,
 * since the API has no total count. The empty-library card and the filter
 * card's folder step are filled in server-side; the filter card gets the
 * filter's name here, as text.
 *
 * @param {object} [meta] - `meta` of a successful images list response
 */
async function updateSetupCards(meta) {
  const middle = document.getElementById('middle-section');
  const emptyCard = document.getElementById('setup-card-empty');
  const filterCard = document.getElementById('setup-card-filter');
  if (!middle || !emptyCard || !filterCard) return;

  // undefined when the lookup fails: no card beats a wrong one.
  const filterId =
    meta?.pagination?.count === 0 ? await readShownFilterId() : undefined;
  const showEmpty = filterId === null;
  // A failed lookup keeps the card's last text; with none yet, the card
  // stays hidden rather than showing blank lines.
  const filterLine = document.getElementById('setup-card-filter-line');
  const showFilter =
    typeof filterId === 'string' &&
    ((await fillFilterCard(filterId)) || Boolean(filterLine?.textContent));

  let target = null;
  if (showEmpty) target = emptyCard;
  else if (showFilter) target = filterCard;
  showSetupCard(middle, [emptyCard, filterCard], target);
}

/**
 * Moves the frame to one card, or to none. .has-setup-card glides the logo.
 * A shown card fades out and is hidden before the next one fades in, so two
 * cards never show at once. Under reduced motion the cards swap in place.
 *
 * @param {Element} middle - #middle-section
 * @param {Element[]} cards - every setup card
 * @param {Element|null} target - the card to show, or null for none
 */
function showSetupCard(middle, cards, target) {
  wantedCard = target;
  const hadCard = middle.classList.contains(SETUP_CARD_CLASS);
  middle.classList.toggle(SETUP_CARD_CLASS, Boolean(target));
  // The running fade-out shows the wanted card when it ends.
  if (cardFadingOut) return;

  const shown = cards.find((card) => !card.hidden) || null;
  if (shown === target) return;

  if (prefersReducedMotion()) {
    cards.forEach((card) => {
      card.classList.remove(...CARD_MOTION_CLASSES);
      card.hidden = card !== target;
    });
    return;
  }

  if (!shown) {
    revealCard(target, hadCard ? CARD_SWAP_IN_CLASS : CARD_IN_CLASS);
    return;
  }

  const outClass = target ? CARD_OUT_CLASS : CARD_LEAVE_CLASS;
  shown.classList.remove(...CARD_MOTION_CLASSES);
  shown.classList.add(outClass);
  cardFadingOut = true;
  afterAnimation(shown, () => {
    shown.hidden = true;
    shown.classList.remove(outClass);
    cardFadingOut = false;
    if (wantedCard) revealCard(wantedCard, CARD_SWAP_IN_CLASS);
  });
}

/**
 * @param {Element} card - the card to show
 * @param {string} inClass - its fade-in class
 */
function revealCard(card, inClass) {
  card.classList.remove(...CARD_MOTION_CLASSES);
  card.classList.add(inClass);
  card.hidden = false;
}

/** @returns {boolean} whether the user asked for reduced motion */
function prefersReducedMotion() {
  return Boolean(
    window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches,
  );
}

/**
 * Runs `done` once the element's own animation ends. A timer of the
 * animation's computed length, plus a margin, covers an animationend that
 * never fires; with no animation at all, `done` runs at once.
 *
 * @param {Element} el - the animated element
 * @param {Function} done - called once
 */
function afterAnimation(el, done) {
  const style = window.getComputedStyle(el);
  const length = toMs(style.animationDuration) + toMs(style.animationDelay);
  if (length <= 0) {
    done();
    return;
  }
  let timer;
  const onEnd = (event) => {
    if (event.target === el) finish();
  };
  const finish = () => {
    clearTimeout(timer);
    el.removeEventListener('animationend', onEnd);
    done();
  };
  timer = setTimeout(finish, length + ANIMATION_END_MARGIN_MS);
  el.addEventListener('animationend', onEnd);
}

/**
 * @param {string} [time] - a CSS time list such as "0.4s" or "200ms, 1s"
 * @returns {number} its longest entry in milliseconds, 0 when unreadable
 */
function toMs(time) {
  const values = String(time || '')
    .split(',')
    .map((part) => {
      const value = parseFloat(part);
      if (Number.isNaN(value)) return 0;
      return part.trim().endsWith('ms') ? value : value * 1000;
    });
  return Math.max(0, ...values);
}

/**
 * Reads which library filter decides the photos of the config this frame
 * shows: its linked filter, when its filtering switch is on. The page names
 * that config in the settings modal's data-config-id.
 *
 * @returns {Promise<string|null|undefined>} the filter id, null when the
 *   config shows every photo, or undefined when it can't be read
 */
async function readShownFilterId() {
  try {
    const configId =
      document.getElementById('settings-modal')?.dataset.configId;
    if (!configId) throw new Error('Config id missing');
    const resource = unwrapResource(
      await fetchJsonApi(buildApiUrl(`configs/${configId}`)),
    );
    if (!resource) throw new Error('Config missing');
    if (!resource.attributes?.library_filter_enabled) return null;
    return resource.relationships?.library_filter?.data?.id ?? null;
  } catch (error) {
    reportError(error, {
      channel: 'silent',
      fallback: 'Filter lookup failed.',
    });
    return undefined;
  }
}

/**
 * Writes the shown filter's name into the filter card. On a failed lookup
 * the card keeps its last text.
 *
 * @param {string} filterId - id of the filter the shown config links
 * @returns {Promise<boolean>} true when the text was written
 */
async function fillFilterCard(filterId) {
  try {
    const doc = await fetchJsonApi(buildApiUrl(`library_filters/${filterId}`));
    const name = unwrapResource(doc)?.attributes?.name;
    if (!name) throw new Error('Filter missing');
    document.getElementById('setup-card-filter-line').textContent =
      `Active filter: ${name}`;
    document.getElementById('setup-card-filter-step').textContent =
      `Settings → Filters → edit or turn off ${name}`;
    return true;
  } catch (error) {
    reportError(error, {
      channel: 'silent',
      fallback: 'Active filter lookup failed.',
    });
    return false;
  }
}

async function requestPreload(imageIds, width, height) {
  try {
    const payload = {
      data: {
        type: 'preload_image_cache_tasks',
        attributes: {
          image_ids: imageIds.slice(0, 5), // Max 5 per spec
          width: Math.floor(width),
          height: Math.floor(height),
        },
      },
    };

    const response = await resilientFetch(buildApiUrl('tasks'), {
      method: 'POST',
      headers: {
        'Content-Type': 'application/vnd.api+json',
        Accept: 'application/vnd.api+json',
      },
      body: JSON.stringify(payload),
    });

    // Preload is best-effort: a conflict, a capacity limit, a rate limit, or any
    // other rejection all mean the display carries on with uncached images.
    if (!response.ok) {
      reportError(new JsonApiError(response.status, []), {
        channel: 'silent',
        fallback: 'Preload request failed, continuing without preload.',
      });
    }
  } catch (error) {
    // Non-critical failure - display continues with uncached images
    reportError(error, {
      channel: 'silent',
      fallback: 'Preload request failed, continuing without preload.',
    });
  }
}

/** External id of the photo the overlay was last refreshed for. */
let _overlayImageId = null;

/**
 * Shows a photo's date, or hides the date group when the photo has none.
 *
 * The whole group is hidden, not just emptied, so decoration a theme hangs
 * on the group (Gallery draws a short rule under the date) never shows with
 * nothing above it. The photo's alt text follows the date: "Photo taken
 * <month year>" when there is one, otherwise it stays empty, which tells a
 * screen reader to skip a photo nothing is known about.
 *
 * The date text and group are shared by every photo, so a late answer for
 * a photo that is no longer on screen leaves them alone; only that photo's
 * own alt text is updated.
 *
 * @param {string} imageId - External id of the photo the answer is for
 * @param {string} [prettyDate] - Formatted date, or nothing when unknown
 */
function showPhotoDate(imageId, prettyDate) {
  if (imageId === _overlayImageId) {
    setIconText(
      document.getElementById('photo-date'),
      'iconoir-camera',
      prettyDate,
    );

    const group = document.getElementById('photo-date-group');
    if (group) {
      group.style.display = prettyDate ? '' : 'none';
      updateSeparators();
    }
  }

  const img = Array.from(imageContainer.querySelectorAll('img')).find(
    (el) => el.getAttribute(IMAGE_ID_ATTR) === imageId,
  );
  if (img) {
    img.alt = prettyDate ? `Photo taken ${prettyDate}` : '';
  }
}

async function displayMetadata(imageId) {
  if (!config.displayDate) return;

  try {
    const url = buildApiUrl(`images_metadata?filter[image]=${imageId}`);
    const response = await resilientFetch(url, {
      headers: displayStatusHeaders(url),
    });
    if (!response.ok) {
      // Rate limiting is already reported globally, and the date is left as-is
      // so the next image can try again.
      if (response.status === 429) return;
      throw new JsonApiError(response.status, []);
    }

    const data = await response.json();
    // Unwrap JSON:API response
    const { resources } = unwrapResourceList(data);
    if (resources.length === 0) {
      showPhotoDate(imageId);
      return;
    }

    const takenDate = Date.parse(resources[0].attributes.taken);

    if (isNaN(takenDate)) {
      showPhotoDate(imageId);
    } else {
      const prettyDate = new Intl.DateTimeFormat('en-US', {
        year: 'numeric',
        month: 'long',
      }).format(takenDate);
      showPhotoDate(imageId, prettyDate);
    }
  } catch (error) {
    reportError(error, {
      channel: 'silent',
      fallback: 'Image metadata unavailable.',
    });
    showPhotoDate(imageId);
  }
}

/**
 * Updates the overlay for a newly shown photo, then signals the change.
 *
 * The `photo-changed` hook is replayed only once the photo date is in place,
 * so a theme's entrance animation never reveals the previous photo's date.
 * displayMetadata() handles its own errors, so the hook fires on every photo.
 *
 * @param {string} imageId - External id of the photo now on screen
 * @returns {Promise<void>}
 */
export function refreshPhotoOverlay(imageId) {
  _overlayImageId = imageId;
  return displayMetadata(imageId).finally(markPhotoChanged);
}

async function buildImage() {
  const nextImage = await getNextImage();

  if (!nextImage) {
    // Queue empty and refill failed - return null
    return null;
  }

  const { width, height } = getWindowDimensions();
  const img = new Image();
  img.src = buildApiUrl(
    `images/${nextImage.id}/display?filter[width]=${width}&filter[height]=${height}`,
  );
  img.setAttribute(IMAGE_ID_ATTR, nextImage.id);
  // Empty until the photo's date is known; see showPhotoDate().
  img.alt = '';
  return img;
}

export function getRandomTransition() {
  const transitions = ['fade', 'slide-left', 'slide-right', 'zoom'];
  return transitions[Math.floor(Math.random() * transitions.length)];
}

export function applyTransition(image, transitionType) {
  const transition =
    transitionType === 'random' ? getRandomTransition() : transitionType;
  const duration = config.transitionInterval / 1000;

  if (transition === 'fade') {
    image.style.animation = `fadeIn ${duration}s linear forwards`;
    image.style.opacity = '1';
    return 'fade';
  } else if (transition === 'slide-left') {
    image.style.animation = `slideInLeft ${duration}s linear forwards`;
    image.style.opacity = '1';
    return 'slide-left';
  } else if (transition === 'slide-right') {
    image.style.animation = `slideInRight ${duration}s linear forwards`;
    image.style.opacity = '1';
    return 'slide-right';
  } else if (transition === 'zoom') {
    image.style.animation = `zoomInTransition ${duration}s linear forwards`;
    image.style.opacity = '1';
    return 'zoom';
  } else if (transition === 'none') {
    image.style.opacity = '1';
    return 'none';
  }
  return 'fade';
}

export function fadeInImage(image, onComplete) {
  const transitionType = applyTransition(image, config.imageTransitionType);

  if (transitionType === 'none') {
    // No transition, apply zoom effect immediately if enabled
    if (config.imageZoomEffect) {
      const zoomDuration = config.refreshInterval / 1000;
      image.style.animation = `zoomIn ${zoomDuration}s linear forwards`;
    }
    if (onComplete) onComplete();
    return;
  }

  // CSS animation-based transitions
  setTimeout(() => {
    if (config.imageZoomEffect) {
      const zoomDuration = config.refreshInterval / 1000;
      image.style.animation = `zoomIn ${zoomDuration}s linear forwards`;
    }
    if (onComplete) onComplete();
  }, config.transitionInterval);
}

async function loadNext(currentImage) {
  try {
    const newImage = await buildImage();

    if (!newImage) {
      // No image available - keep current image, retry after refresh interval
      setTimeout(() => {
        loadNext(currentImage);
      }, config.refreshInterval);
      return;
    }

    newImage.classList.add('main-img');

    newImage.onload = () => {
      imageContainer.appendChild(newImage);

      setTimeout(() => {
        // Settings changed since the page loaded: reload instead of showing
        // the next photo, so the current one is never cut short.
        if (liveSettings?.reloadAtPhotoChange()) return;
        fadeInImage(newImage, () => {
          imageContainer.removeChild(currentImage);
        });
        refreshPhotoOverlay(newImage.getAttribute(IMAGE_ID_ATTR));
        startProgress();
        loadNext(newImage);
      }, config.refreshInterval);
    };
  } catch {
    // On fetch failure: keep current image, retry after refreshInterval
    setTimeout(() => {
      loadNext(currentImage);
    }, config.refreshInterval);
  }
}

async function startImages() {
  try {
    const newImage = await buildImage();

    if (!newImage) {
      // No images available - retry after refresh interval
      setTimeout(() => {
        startImages();
      }, config.refreshInterval);
      return;
    }

    newImage.onload = () => {
      newImage.classList.add('main-img');
      imageContainer.appendChild(newImage);

      fadeInImage(newImage);
      refreshPhotoOverlay(newImage.getAttribute(IMAGE_ID_ATTR));
      startProgress();
      loadNext(newImage);
    };
  } catch {
    // On fetch failure: retry after refreshInterval
    setTimeout(() => {
      startImages();
    }, config.refreshInterval);
  }
}

function displayClock() {
  const now = new Date();

  // Display current date
  const currentDate = new Intl.DateTimeFormat('en-US', {
    year: 'numeric',
    month: 'long',
    day: 'numeric',
  }).format(now);
  setIconText(
    document.getElementById('current-date'),
    'iconoir-calendar',
    currentDate,
  );

  // Display current time without seconds
  const timeString = now.toLocaleTimeString('en-US', {
    hour: 'numeric',
    minute: '2-digit',
    hour12: true,
  });
  setIconText(
    document.getElementById('current-time'),
    'iconoir-clock',
    timeString,
  );

  setTimeout(displayClock, CLOCK_REFRESH_MS);
}

/**
 * Performs one weather fetch and renders the result.
 *
 * Returns the underlying promise so a caller can wait for the attempt to
 * settle before scheduling another one. Resolves either way: a failure is
 * reported through the indicator channel rather than propagated.
 *
 * @param {Object} [options]
 * @param {AbortSignal} [options.signal] - Cancels the in-flight request. An
 *   abort is reported like any other failure, so the slot degrades.
 * @returns {Promise<void>|undefined} Settles when the attempt completes;
 *   undefined when the weather plugin is disabled and no request is made.
 */
export function displayWeather({ signal } = {}) {
  const weatherGroup = document.getElementById('weather-group');
  if (!config.plugins || !config.plugins.includes('weather')) {
    weatherGroup.style.display = 'none';
    return;
  }
  // Fetch weather data from plugin API (JSON:API format)
  return fetchJsonApi(buildApiUrl('plugins/weather/current'), { signal })
    .then((jsonApiDoc) => {
      const resource = unwrapResource(jsonApiDoc);
      if (resource && resource.attributes) {
        const { temperature, temperature_scale } = resource.attributes;
        const formatted = formatWeatherTemp(temperature, temperature_scale);
        setIconText(
          document.getElementById('weather-temp'),
          'iconoir-temperature-high',
          formatted,
        );
      }
    })
    .catch((error) => {
      // A failure leaves the slot in an unavailable state rather than blank,
      // which is indistinguishable from the plugin being disabled. The refresh
      // loop clears it on the next successful attempt. The group stays visible
      // for the same reason.
      reportError(error, {
        channel: 'indicator',
        fallback: 'Weather is unavailable.',
        onDegrade: () => {
          const target = document.getElementById('weather-temp');
          const tempIcon = document.createElement('i');
          tempIcon.className = 'iconoir-temperature-high';
          const warnIcon = document.createElement('i');
          warnIcon.className = 'iconoir-warning-triangle weather-warning-icon';
          target.replaceChildren(
            tempIcon,
            document.createTextNode(' '),
            warnIcon,
          );
        },
      });
    });
}

// Whether a refresh chain already owns the weather slot. Since a chain
// schedules its next attempt only after the current one settles, this flag is
// the whole guard: without it, two synchronous entries would each fire an
// immediate request and leave two permanent chains.
let _weatherLoopRunning = false;

/**
 * Starts the weather refresh loop, or does nothing if it is already running.
 *
 * Self-scheduling and non-overlapping: the next attempt is scheduled only once
 * the current one settles, so resilientFetch's internal 429 retry chain is
 * never outrun and a failing endpoint is never amplified. Because settlement
 * drives scheduling, an attempt that never settles on its own would stall the
 * loop for the life of the page; each attempt is therefore aborted after
 * WEATHER_REFRESH_MS, which caps the gap a stalled request can open at two
 * intervals rather than forever. Failures, including that abort, do not end the
 * loop. Does not start when the weather plugin is disabled, in which case the
 * single displayWeather() call still hides the group before updateSeparators()
 * measures it.
 */
export function refreshWeather() {
  if (_weatherLoopRunning) {
    return;
  }

  const controller = new AbortController();
  const attempt = displayWeather({ signal: controller.signal });
  if (!attempt) {
    // Plugin disabled: the group is hidden and there is nothing to poll.
    return;
  }

  _weatherLoopRunning = true;

  const deadlineId = setTimeout(() => controller.abort(), WEATHER_REFRESH_MS);

  const scheduleNext = () => {
    clearTimeout(deadlineId);
    setTimeout(() => {
      _weatherLoopRunning = false;
      refreshWeather();
    }, WEATHER_REFRESH_MS);
  };

  // Both settlement paths schedule. displayWeather resolves even on failure, so
  // a rejection here means its own reporting threw; the loop has to outlive
  // that, and the rejection must not reach the global handler as a user toast.
  attempt.then(scheduleNext, (error) => {
    console.debug('[weather] refresh attempt rejected unexpectedly', error);
    scheduleNext();
  });
}

function showSpotifyBar(text) {
  setIconText(
    document.getElementById('spotify-now-playing'),
    'iconoir-spotify spotify-icon',
    text,
  );
  const bar = document.getElementById('spotify-bar');
  bar.style.display = 'flex';
  bar.classList.add('bar-fade-in');
}

let spotifyAuthLinkActive = false;
let spotifyAuthRequestInFlight = false;

function showSpotifyAuthLink(authUrl, reason) {
  const reconnect = reason === 'expired';
  const label = reconnect ? 'Expired - Reconnect Spotify' : 'Connect Spotify';
  const tooltip = reconnect
    ? 'Spotify connection expired - Click to reconnect'
    : 'Connect Spotify';
  const link = document.createElement('a');
  link.href = authUrl;
  link.title = tooltip;
  link.className = reconnect
    ? 'spotify-reconnect-link'
    : 'spotify-connect-link';

  const icon = document.createElement('i');
  icon.className = reconnect
    ? 'iconoir-spotify spotify-icon spotify-expired'
    : 'iconoir-spotify spotify-icon';
  const text = document.createElement('span');
  text.textContent = label;
  link.append(icon, text);

  const spotifyDiv = document.getElementById('spotify-now-playing');
  spotifyDiv.replaceChildren(link);
  const bar = document.getElementById('spotify-bar');
  bar.style.display = 'flex';
  bar.classList.add('bar-fade-in');
}

async function showSpotifyAuthorization(reason) {
  if (spotifyAuthLinkActive || spotifyAuthRequestInFlight) {
    return;
  }

  spotifyAuthRequestInFlight = true;
  try {
    const response = await fetchJsonApi(buildApiUrl('plugins/spotify/auth'));
    const resource = unwrapResource(response);

    if (!resource || !resource.attributes.auth_url) {
      showSpotifyBar();
      return;
    }

    showSpotifyAuthLink(resource.attributes.auth_url, reason);
    spotifyAuthLinkActive = true;
  } catch (error) {
    // Any failure here (429, 500, 503) leaves the bar in its icon-only state.
    // The render is unconditional rather than driven by the reporter, because a
    // suppressed 429 must not leave stale track text on the bar.
    reportError(error, {
      channel: 'indicator',
      fallback: 'Spotify authorization is unavailable.',
    });
    showSpotifyBar();
  } finally {
    spotifyAuthRequestInFlight = false;
  }
}

export async function getNowPlaying() {
  try {
    const response = await fetchJsonApi(buildApiUrl('plugins/spotify/status'));
    const resource = unwrapResource(response);

    spotifyAuthLinkActive = false;

    // Check if plugin is configured
    if (!resource || !resource.attributes.configured) {
      showSpotifyBar();
      return;
    }

    // Check if anything is playing
    if (!resource.attributes.is_playing) {
      showSpotifyBar();
      return;
    }

    // Get track from included resources
    const trackId = resource.relationships?.track?.data?.id;
    const track = response.included?.find(
      (r) => r.type === 'spotify_tracks' && r.id === trackId,
    );

    if (track) {
      showSpotifyBar(`${track.attributes.artist} - ${track.attributes.song}`);
    } else {
      showSpotifyBar();
    }
  } catch (error) {
    if (error instanceof JsonApiError) {
      if (error.status === 401) {
        const authError = error.errors[0];
        if (authError?.code === 'spotify_authorization_required') {
          const reason = authError.detail?.includes('expired')
            ? 'expired'
            : 'missing';
          await showSpotifyAuthorization(reason);
          return;
        }
      }

      // On 429 or other errors: show icon only
      if (error.status === 429) {
        if (!spotifyAuthLinkActive) {
          showSpotifyBar();
        }
        return;
      }
    }

    reportError(error, {
      channel: 'indicator',
      fallback: 'Spotify is unavailable.',
      onDegrade: () => {
        if (!spotifyAuthLinkActive) {
          showSpotifyBar();
        }
      },
    });
  }
}

function refreshSpotify() {
  getNowPlaying();
  setTimeout(refreshSpotify, SPOTIFY_REFRESH_MS);
}

export function init() {
  // Installed first so a rejection from anything below still reaches the user.
  installGlobalRejectionHandler();
  initSettingsModal();
  initIdleCursor();
  // A frame with keep-awake off starts no wake lock or video and sends no
  // keep-awake status.
  const keepAwake = document.body.dataset.keepAwake !== 'false';
  if (keepAwake) {
    initKeepAwake();
  }
  initDisplayStatus({ keepAwake });
  initFullscreenButton();
  initFrameLink();
  startImages();

  if (config.displayClock) {
    window.onload = displayClock;
  } else {
    document.getElementById('current-date-group').style.display = 'none';
    document.getElementById('current-time-group').style.display = 'none';
  }

  if (!config.displayDate) {
    document.getElementById('photo-date-group').style.display = 'none';
  }

  refreshWeather();

  // Hide separators between hidden groups
  updateSeparators();

  if (config.plugins && config.plugins.includes('spotify')) {
    refreshSpotify();
  }
}

export function updateSeparators() {
  const bottomBar = document.getElementById('bottom-bar');
  const groups = bottomBar.querySelectorAll('.info-group');
  const separators = bottomBar.querySelectorAll('.group-separator');

  // Hide all separators first
  separators.forEach((sep) => (sep.style.display = 'none'));

  // Show separators only between visible groups
  const visibleGroups = Array.from(groups).filter(
    (g) => g.style.display !== 'none',
  );
  visibleGroups.forEach((group, index) => {
    if (index < visibleGroups.length - 1) {
      const sep = group.nextElementSibling;
      if (sep && sep.classList.contains('group-separator')) {
        sep.style.display = '';
      }
    }
  });

  // Hide bottom bar entirely when no groups are visible
  if (visibleGroups.length === 0) {
    bottomBar.style.display = 'none';
  } else {
    bottomBar.style.display = 'flex';
    bottomBar.classList.add('bar-fade-in');
  }
}

/**
 * The region the settings form occupies, used as the failure target for a
 * config load. Falls back to the modal itself if no tab is active.
 *
 * @param {Element} modal - The settings modal
 * @returns {Element} - The element a load failure renders into
 */
function settingsBody(modal) {
  return modal.querySelector('.tab-content.active') || modal;
}

/**
 * Removes a config-load placeholder from whichever tab it was rendered into.
 * Scoped to direct children of a tab so it cannot disturb the placeholder rows
 * the plugin, preset, and task lists render inside their tables.
 *
 * @param {Element} modal - The settings modal
 */
function clearSettingsPlaceholder(modal) {
  modal
    .querySelectorAll(`.tab-content > .${ERROR_PLACEHOLDER_CLASS}`)
    .forEach((node) => node.remove());
}

/**
 * Theme control state, scoped to the module so loadConfig() and
 * loadThemeOptions() can settle in either order without deciding the
 * selected value by timing.
 *
 * The stored theme travels through `_pendingStoredTheme` until options
 * exist; applying `.value` to a <select> with no matching <option> silently
 * leaves the first option selected, and a later save would then persist
 * that as the user's choice. `_themeOptionsLoaded` guards against applying
 * the stored value before any option exists at all, and
 * `_themesFetchFailed` records that the registry is unknown so the stored
 * id can still be offered as the sole option whenever it arrives.
 */
let _pendingStoredTheme = null;
let _themeOptionsLoaded = false;
let _themesFetchFailed = false;

/**
 * Applies the stored theme to #setting-theme once options exist.
 *
 * Safe to call from either loadConfig() or loadThemeOptions(), in either
 * order: the first call to supply both a stored value and a populated
 * select wins, and later calls are no-ops once applied.
 *
 * When the themes fetch failed, this also builds the degraded single-option
 * control. That has to happen here rather than only in the fetch's catch
 * block: the failure can settle before the config response, and at that
 * point the stored id is not known yet. Leaving the select empty in that
 * ordering would make every save submit `theme: ""`, which the serializer
 * rejects, blocking saves of unrelated settings.
 */
function applyPendingStoredTheme() {
  if (!_themeOptionsLoaded || _pendingStoredTheme == null) {
    return;
  }
  const select = document.getElementById('setting-theme');
  const hasOption = Array.from(select.options).some(
    (opt) => opt.value === _pendingStoredTheme,
  );
  if (hasOption) {
    select.value = _pendingStoredTheme;
    return;
  }
  if (_themesFetchFailed) {
    // The only id we can offer is the one the config already stores, so a
    // save cannot change the theme by accident even though the control
    // still "works". The id is shown alongside the label because it is the
    // only name available without the registry.
    const option = document.createElement('option');
    option.value = _pendingStoredTheme;
    option.textContent = `Current theme (${_pendingStoredTheme})`;
    select.replaceChildren(option);
    select.value = _pendingStoredTheme;
  }
}

/**
 * Fetches the themes collection and populates #setting-theme.
 *
 * Follows `links.next` until exhausted so the dropdown is complete
 * regardless of page size, capped at ten pages so a pathological response
 * cannot hammer a throttled endpoint. On failure, degrades to a single
 * option showing the currently stored theme and reports through the
 * view-placeholder channel; a themes failure never blocks saving unrelated
 * settings.
 */
export async function loadThemeOptions() {
  const select = document.getElementById('setting-theme');
  const modal = document.getElementById('settings-modal');
  const MAX_PAGES = 10;

  const themes = [];
  let url = buildApiUrl('themes');
  let pagesFetched = 0;

  try {
    while (url && pagesFetched < MAX_PAGES) {
      const doc = await fetchJsonApi(url);
      const { resources, links } = unwrapResourceList(doc);
      themes.push(...resources.map((r) => ({ id: r.id, ...r.attributes })));
      pagesFetched++;
      url = links.next || null;
    }
    if (url && pagesFetched >= MAX_PAGES) {
      console.debug(
        '[loadThemeOptions] stopped at the ten-page cap with more pages remaining',
      );
    }

    select.replaceChildren(
      ...themes.map((theme) => {
        const option = document.createElement('option');
        option.value = theme.id;
        option.textContent = theme.label;
        if (theme.description) {
          option.title = theme.description;
        }
        return option;
      }),
    );
    _themeOptionsLoaded = true;
    _themesFetchFailed = false;
    applyPendingStoredTheme();
  } catch (error) {
    // Degraded state: the stored theme becomes the only option, applied here
    // if it is already known and by the next applyPendingStoredTheme() call
    // if the config load has not settled yet.
    select.replaceChildren();
    _themeOptionsLoaded = true;
    _themesFetchFailed = true;
    applyPendingStoredTheme();
    reportError(error, {
      channel: 'view',
      fallback: 'Failed to load themes.',
      target: settingsBody(modal),
    });
  }
}

export async function loadConfig() {
  const modal = document.getElementById('settings-modal');
  const configId = editedConfigId();
  const saveBtn = document.getElementById('save-settings');
  const picker = document.getElementById('setting-config-picker');
  const token = ++pickToken;
  const stale = () => token !== pickToken;

  // Nothing can be saved, and no other config picked, until this config's
  // values are in the form.
  modal.dataset.configLoaded = 'false';
  formLoading = true;
  if (saveBtn) saveBtn.disabled = true;
  if (picker) picker.disabled = true;

  try {
    const doc = await fetchJsonApi(buildApiUrl(`configs/${configId}`));
    if (stale()) return;
    const resource = unwrapResource(doc);
    if (!resource) throw new Error('Failed to load config');

    const config = { id: resource.id, ...resource.attributes };

    // The default config's values are read before the form is touched, so
    // a load that loses the race leaves no half-filled form behind.
    let defaults = null;
    if (!config.is_active) {
      try {
        defaults = (await readDefaultConfig())?.attributes ?? null;
      } catch (error) {
        reportError(error, {
          channel: 'silent',
          fallback: 'Default config lookup failed.',
        });
      }
      if (stale()) return;
    }

    modal.dataset.configName = config.name;
    modal.dataset.configPlugins = JSON.stringify(config.plugins || []);
    document.getElementById('setting-date').checked = config.display_date;
    document.getElementById('setting-clock').checked = config.display_clock;
    document.getElementById('setting-refresh').value =
      config.image_refresh_interval;
    document.getElementById('setting-transition').value =
      config.image_transition_interval;
    document.getElementById('setting-zoom').checked = config.image_zoom_effect;
    document.getElementById('setting-transition-type').value =
      config.image_transition_type;
    document.getElementById('setting-cache-timeout').value =
      config.image_cache_timeout;
    document.getElementById('setting-timezone').value = config.timezone;
    document.getElementById('setting-fill-mode').value = config.image_fill_mode;
    document.getElementById('setting-force-date-path').checked =
      config.force_date_from_path;
    if (config.is_active) {
      defaultConfigId = config.id;
      lockDefaultOnlyFields(true, null);
    } else {
      lockDefaultOnlyFields(false, defaults);
    }
    _pendingStoredTheme = config.theme;
    applyPendingStoredTheme();

    clearSettingsPlaceholder(modal);
    modal.dataset.configLoaded = 'true';
    if (saveBtn) saveBtn.disabled = false;
  } catch (error) {
    if (stale()) return;
    // No settings input carries a server-rendered value, so a failed load
    // leaves every field blank. Saving from that state would submit an empty
    // plugin list and null intervals, so the form is marked unloaded and
    // saving stays blocked until a load succeeds.
    modal.dataset.configLoaded = 'false';
    if (saveBtn) saveBtn.disabled = true;
    reportError(error, {
      channel: 'view',
      fallback: 'Failed to load settings. Close and reopen settings to retry.',
      target: settingsBody(modal),
    });
  } finally {
    // Only the latest load hands the picker back. A picker with no options
    // stays off: its own list read failed or has not filled it yet.
    if (!stale()) {
      formLoading = false;
      if (picker && picker.options.length > 0) picker.disabled = false;
    }
  }
}

/**
 * Reads a config's filter choice as it is now, for a save to send back
 * unchanged. A config PUT or POST must always carry it, and the Filters tab
 * may have changed it since the form loaded.
 *
 * @param {string} configId - the config being saved
 * @returns {Promise<{enabled: boolean, relationships: object}>}
 */
async function readFilterChoice(configId) {
  const resource = unwrapResource(
    await fetchJsonApi(buildApiUrl(`configs/${configId}`)),
  );
  if (!resource) throw new Error('Config not found');
  return {
    enabled: Boolean(resource.attributes?.library_filter_enabled),
    relationships: configRelationships(resource),
    attributes: resource.attributes || {},
  };
}

/**
 * A config resource's relationships, to send back on a full PUT.
 *
 * @param {object} resource - a configs resource from a GET
 * @returns {object} its library_filter relationship
 */
function configRelationships(resource) {
  return {
    library_filter: {
      data: resource.relationships?.library_filter?.data ?? null,
    },
  };
}

export async function saveConfig() {
  const modal = document.getElementById('settings-modal');
  let configId = editedConfigId();
  const configName = modal.dataset.configName;
  const cancelBtn = document.getElementById('cancel-settings');

  // Blank fields from a failed load must never be submitted: the save button is
  // already disabled, and this guard also covers a programmatic call.
  if (modal.dataset.configLoaded === 'false') {
    reportError(new Error('Settings were never loaded'), {
      channel: 'form',
      fallback: 'Settings could not be loaded, so they cannot be saved.',
    });
    return false;
  }

  const configAttributes = {
    display_date: document.getElementById('setting-date').checked,
    display_clock: document.getElementById('setting-clock').checked,
    image_refresh_interval: parseInt(
      document.getElementById('setting-refresh').value,
    ),
    image_transition_interval: parseInt(
      document.getElementById('setting-transition').value,
    ),
    image_zoom_effect: document.getElementById('setting-zoom').checked,
    image_transition_type: document.getElementById('setting-transition-type')
      .value,
    image_cache_timeout: parseInt(
      document.getElementById('setting-cache-timeout').value,
    ),
    timezone: document.getElementById('setting-timezone').value,
    image_fill_mode: document.getElementById('setting-fill-mode').value,
    force_date_from_path: document.getElementById('setting-force-date-path')
      .checked,
    plugins: JSON.parse(modal.dataset.configPlugins || '[]'),
    theme: document.getElementById('setting-theme').value,
  };

  try {
    const filterChoice = await readFilterChoice(configId);
    configAttributes.library_filter_enabled = filterChoice.enabled;
    // While another config is edited, the default-only fields show the
    // default config's values, so they are not taken from the form. A
    // config PUT is complete and a preset copy would fall back to the
    // model defaults, so the edited config's own stored values go back
    // instead, and nothing changes.
    if (!filterChoice.attributes.is_active) {
      configAttributes.image_cache_timeout =
        filterChoice.attributes.image_cache_timeout;
      configAttributes.force_date_from_path =
        filterChoice.attributes.force_date_from_path;
    }

    // A preset is read-only, so saving it creates a custom copy. Naming the
    // preset as source_config lets the server give the copy the preset's
    // active state and move every frame group on the preset to the copy.
    if (configName && isPresetName(configName)) {
      const createDoc = await fetchJsonApi(buildApiUrl('configs'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/vnd.api+json' },
        body: JSON.stringify(
          buildResourceDocument(
            'configs',
            null,
            { ...configAttributes, is_active: true },
            {
              ...filterChoice.relationships,
              source_config: { data: { type: 'configs', id: configId } },
            },
          ),
        ),
      });
      const newConfig = unwrapResource(createDoc);
      if (!newConfig) {
        throw new Error('Failed to create custom config');
      }
      // The copy replaces the preset for every group and, when the preset
      // was active, for ungrouped frames. So when this frame showed the
      // preset, it now shows the copy.
      if (configId === modal.dataset.configId) {
        modal.dataset.configId = newConfig.id;
      }
      configId = newConfig.id;
      pickedConfigId = configId;
      modal.dataset.configName = newConfig.attributes.name;
      loadConfigPicker();

      console.log('Settings saved successfully');
      modal.dataset.changesSaved = 'true';
      cancelBtn.textContent = 'Reload Now';
      cancelBtn.classList.remove('btn-secondary');
      cancelBtn.classList.add('btn-primary');
      return true;
    }

    configAttributes.name = modal.dataset.configName;

    await fetchJsonApi(buildApiUrl(`configs/${configId}`), {
      method: 'PUT',
      body: JSON.stringify(
        buildResourceDocument(
          'configs',
          configId,
          configAttributes,
          filterChoice.relationships,
        ),
      ),
    });

    console.log('Settings saved successfully');

    // Mark that changes were saved
    modal.dataset.changesSaved = 'true';

    // Change cancel button to reload button
    cancelBtn.textContent = 'Reload Now';
    cancelBtn.classList.remove('btn-secondary');
    cancelBtn.classList.add('btn-primary');

    return true;
  } catch (error) {
    reportError(error, {
      channel: 'form',
      fallback: 'Failed to save settings.',
      disable: document.getElementById('save-settings'),
    });

    return false;
  }
}

export async function startTask(taskType) {
  const toast = document.getElementById('task-toast');
  const bar = document.getElementById('task-toast-bar');
  const text = document.getElementById('task-toast-text');

  // Map old task_type values to JSON:API types
  const typeMapping = {
    reset_image_count: 'reset_image_count_tasks',
    clear_cache: 'clear_cache_tasks',
    rescan_library: 'rescan_library_tasks',
  };
  const jsonApiType = typeMapping[taskType] || taskType;

  try {
    const data = await fetchJsonApi(buildApiUrl('tasks'), {
      method: 'POST',
      body: JSON.stringify({
        data: {
          type: jsonApiType,
          attributes: {},
        },
      }),
    });
    const task = data.data;
    pollTask(task.id, task.attributes.label);
    return task;
  } catch (error) {
    // A conflict means a task of this type is already pending or running, so
    // the reason belongs on the task toast next to that task's progress.
    if (error instanceof JsonApiError && error.status === 409) {
      toast.classList.add('show');
      bar.style.width = '0%';
      text.textContent = error.errors?.[0]?.detail || 'Task already running';
      setTimeout(() => toast.classList.remove('show'), 3000);
      return null;
    }

    reportError(error, {
      channel: 'action',
      fallback: 'Failed to start task',
    });
    return null;
  }
}

// Registry of active poll controllers, keyed by task external ID.
// Prevents duplicate pollers for the same task within one browser page.
const _activePollers = new Map();

// Normal polling cadence after a successful response settles (milliseconds).
const POLL_INTERVAL_MS = 3000;

/**
 * Starts or replaces the poll controller for a given task.
 *
 * Maintains at most one active controller per task identifier. If a controller
 * already exists for the task, it is cancelled before the new one starts,
 * preventing duplicate concurrent pollers for the same task.
 *
 * The controller is self-scheduling: it issues one request, waits for it to
 * settle, then schedules the next iteration — never overlapping. On 429 it
 * schedules exactly one subsequent iteration after the Retry-After delay
 * without an internal retry chain. On a terminal response the controller
 * marks itself terminal before any UI work, cancelling all future scheduling
 * and suppressing stale continuations.
 *
 * @param {string} taskId - The task external identifier
 * @param {string} label  - Human-readable task label for the toast
 */
export function pollTask(taskId, label) {
  const toast = document.getElementById('task-toast');
  const bar = document.getElementById('task-toast-bar');
  const text = document.getElementById('task-toast-text');

  // Cancel any existing controller for this task ID before creating a new one.
  const existing = _activePollers.get(taskId);
  if (existing) {
    existing.cancel();
  }

  // Controller state
  const controller = {
    terminal: false,
    _timerId: null,
    cancel() {
      this.terminal = true;
      if (this._timerId !== null) {
        clearTimeout(this._timerId);
        this._timerId = null;
      }
      _activePollers.delete(taskId);
    },
  };

  _activePollers.set(taskId, controller);

  toast.classList.add('show');
  text.textContent = `${label} 0%`;
  bar.style.width = '0%';

  /**
   * Executes one poll iteration. Checks controller identity and terminal state
   * before issuing the request and before any UI mutation, preventing stale
   * continuations from a replaced or cancelled controller from having effects.
   */
  async function runIteration() {
    // Guard: do nothing if this controller has been superseded or cancelled.
    if (controller.terminal || _activePollers.get(taskId) !== controller) {
      return;
    }

    let response;
    try {
      response = await taskPollFetch(buildApiUrl(`tasks/${taskId}`));
    } catch {
      // Network failure: retain existing toast state, stop polling.
      if (!controller.terminal && _activePollers.get(taskId) === controller) {
        controller.cancel();
        toast.classList.remove('show');
      }
      return;
    }

    // Stale-continuation guard: check identity again after the async boundary.
    if (controller.terminal || _activePollers.get(taskId) !== controller) {
      return;
    }

    if (response.status === 429) {
      // Backoff: one subsequent iteration after Retry-After; no internal retry.
      const waitSeconds = parseRetryAfter(response);
      console.debug(
        `[pollTask:${taskId}] 429 received, scheduling next poll in ${waitSeconds}s`,
      );
      controller._timerId = setTimeout(() => {
        controller._timerId = null;
        runIteration();
      }, waitSeconds * 1000);
      return;
    }

    if (!response.ok) {
      // Unexpected non-429 error: retain current toast state, stop polling.
      controller.cancel();
      return;
    }

    let data;
    try {
      data = await response.json();
    } catch {
      controller.cancel();
      return;
    }

    // Stale-continuation guard: check identity again after JSON parsing.
    if (controller.terminal || _activePollers.get(taskId) !== controller) {
      return;
    }

    const task = data.data.attributes;

    if (task.status === 'completed' || task.status === 'failed') {
      // Mark terminal BEFORE any UI work to block all future scheduling.
      controller.cancel();
      if (task.status === 'completed') {
        bar.style.width = '100%';
        text.textContent = `${label} Done!`;
      } else {
        text.textContent = `${label} Failed: ${task.error}`;
      }
      setTimeout(() => toast.classList.remove('show'), 3000);
      return;
    }

    // Nonterminal success: update progress, schedule next iteration.
    bar.style.width = `${task.progress}%`;
    text.textContent = `${label} ${task.progress}%`;

    controller._timerId = setTimeout(() => {
      controller._timerId = null;
      runIteration();
    }, POLL_INTERVAL_MS);
  }

  // Schedule the first iteration.
  controller._timerId = setTimeout(() => {
    controller._timerId = null;
    runIteration();
  }, POLL_INTERVAL_MS);
}

let taskPage = 1;
let presetPage = 1;

let pluginPage = 1;

export async function loadPlugins(page = 1) {
  pluginPage = page;
  document.getElementById('plugin-list-view').style.display = '';
  document.getElementById('plugin-detail-view').style.display = 'none';
  document.getElementById('main-actions').style.display = '';
  document.getElementById('plugin-detail-actions').style.display = 'none';
  const body = document.getElementById('plugin-list-body');
  const modal = document.getElementById('settings-modal');
  const prev = document.getElementById('plugin-page-prev');
  const next = document.getElementById('plugin-page-next');
  const info = document.getElementById('plugin-page-info');
  const enabledPlugins = JSON.parse(modal.dataset.configPlugins || '[]');

  try {
    const doc = await fetchJsonApi(buildApiUrl(`plugins?page[number]=${page}`));
    const { resources, meta, links } = unwrapResourceList(doc);

    // Build each row with DOM APIs so plugin name and description reach the
    // table as text, not as parsed markup, and the toggle's data-name carries
    // characters like `"` without breaking the attribute. Listeners are wired
    // on the elements as they are created, rather than by re-querying the
    // table after an innerHTML assignment.
    const rows = resources.map((r) =>
      buildPluginRow({ id: r.id, ...r.attributes }, enabledPlugins, modal),
    );
    body.replaceChildren(...rows);

    const count = meta.pagination?.count || resources.length;
    const pageSize = meta.pagination?.page_size || 5;
    const totalPages = Math.ceil(count / pageSize) || 1;
    info.textContent = `Page ${page} of ${totalPages}`;
    prev.disabled = !links.prev;
    next.disabled = !links.next;
  } catch (error) {
    reportError(error, {
      channel: 'view',
      fallback: 'Failed to load plugins',
      target: body,
      colspan: 4,
    });
  }
}

/**
 * Builds a single plugin-list row using DOM APIs, with the toggle and
 * Configure listeners attached to the new elements.
 *
 * @param {{id: string, name: string, description?: string}} plugin
 * @param {string[]} enabledPlugins - Shared array of currently enabled plugin names (mutated by the toggle).
 * @param {HTMLElement} modal - The settings modal element carrying data-config-plugins.
 * @returns {HTMLTableRowElement}
 */
function buildPluginRow(plugin, enabledPlugins, modal) {
  const row = document.createElement('tr');

  const nameCell = document.createElement('td');
  nameCell.textContent = plugin.name;

  const descCell = document.createElement('td');
  descCell.textContent = plugin.description || '';

  const configureCell = document.createElement('td');
  const configureBtn = document.createElement('button');
  configureBtn.type = 'button';
  configureBtn.className = 'btn btn-secondary btn-sm plugin-configure-btn';
  configureBtn.dataset.id = plugin.id;
  configureBtn.textContent = 'Configure';
  configureBtn.addEventListener('click', () => openPluginDetail(plugin.id));
  configureCell.append(configureBtn);

  const toggleCell = document.createElement('td');
  const toggleLabel = document.createElement('label');
  toggleLabel.className = 'toggle-switch plugin-toggle-wrap';
  const toggleInput = document.createElement('input');
  toggleInput.type = 'checkbox';
  toggleInput.className = 'plugin-toggle';
  toggleInput.dataset.name = plugin.name;
  // The switch has no visible text of its own, so a screen reader would
  // announce only "checkbox". Naming it after the plugin says which one.
  toggleInput.setAttribute('aria-label', plugin.name);
  toggleInput.checked = enabledPlugins.includes(plugin.name);
  const toggleSlider = document.createElement('span');
  toggleSlider.className = 'slider';
  toggleLabel.append(toggleInput, toggleSlider);
  toggleCell.append(toggleLabel);

  // Toggles only update local state — Save button does the PUT.
  toggleInput.addEventListener('change', () => {
    const name = toggleInput.dataset.name;
    if (toggleInput.checked) {
      if (!enabledPlugins.includes(name)) enabledPlugins.push(name);
    } else {
      const idx = enabledPlugins.indexOf(name);
      if (idx > -1) enabledPlugins.splice(idx, 1);
    }
    modal.dataset.configPlugins = JSON.stringify(enabledPlugins);
  });

  row.append(nameCell, descCell, configureCell, toggleCell);
  return row;
}

export function validateCoordinates(value) {
  const trimmed = value.trim();
  if (trimmed === '') return true;

  const parts = trimmed.split(',');
  if (parts.length !== 2) return false;

  const latStr = parts[0].trim();
  const lonStr = parts[1].trim();
  if (latStr === '' || lonStr === '') return false;

  const lat = Number(latStr);
  const lon = Number(lonStr);
  if (isNaN(lat) || isNaN(lon)) return false;

  return lat >= -90 && lat <= 90 && lon >= -180 && lon <= 180;
}

export const PLUGIN_ACTION_HANDLERS = {
  geolocation: (_input) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'action-btn';
    setIconText(btn, 'iconoir-map-pin');
    btn.title = 'Look up coordinates';
    btn.setAttribute('aria-label', 'Look up coordinates');
    btn.addEventListener('click', () => {
      window.open('https://www.latlong.net', '_blank');
      setIconText(btn, 'iconoir-globe');
      setTimeout(() => {
        setIconText(btn, 'iconoir-map-pin');
      }, 1500);
    });

    return btn;
  },
};

async function openPluginDetail(pluginId) {
  const listView = document.getElementById('plugin-list-view');
  const detailView = document.getElementById('plugin-detail-view');
  const nameEl = document.getElementById('plugin-detail-name');
  const formEl = document.getElementById('plugin-detail-form');
  const saveBtn = document.getElementById('plugin-detail-save');

  // Reveals the detail region and wires its Back button. Both the loaded form
  // and a load failure need this, so a failure is visible and still escapable.
  const showDetailView = () => {
    listView.style.display = 'none';
    detailView.style.display = '';
    document.getElementById('main-actions').style.display = 'none';
    document.getElementById('plugin-detail-actions').style.display = '';

    const backBtn = document.getElementById('plugin-detail-back');
    const newBack = backBtn.cloneNode(true);
    backBtn.parentNode.replaceChild(newBack, backBtn);
    newBack.addEventListener('click', () => loadPlugins(pluginPage));
  };

  let doc;
  try {
    doc = await fetchJsonApi(buildApiUrl(`plugins/${pluginId}`));
  } catch (error) {
    nameEl.textContent = '';
    formEl.replaceChildren();
    reportError(error, {
      channel: 'view',
      fallback: 'Failed to load plugin settings.',
      target: formEl,
    });
    // Nothing to submit without the schema and current values.
    saveBtn.disabled = true;
    showDetailView();
    return;
  }

  const resource = unwrapResource(doc);
  if (!resource) return;
  const plugin = { id: resource.id, ...resource.attributes };

  saveBtn.disabled = false;
  nameEl.textContent = plugin.name;
  formEl.innerHTML = '';

  (plugin.settings_schema || []).forEach((field) => {
    const div = document.createElement('div');
    div.className = 'setting-item';

    const label = document.createElement('label');
    label.textContent = field.label;
    div.appendChild(label);

    const row = document.createElement('div');
    row.className = 'field-row';

    let input;
    if (field.type === 'select') {
      input = document.createElement('select');
      input.className = 'select-input';
      (field.options || []).forEach((opt) => {
        const option = document.createElement('option');
        option.value = opt;
        option.textContent = opt;
        input.appendChild(option);
      });
      input.value = plugin.settings[field.key] || '';
    } else if (field.type === 'toggle') {
      const toggleLabel = document.createElement('label');
      toggleLabel.className = 'toggle-switch';
      input = document.createElement('input');
      input.type = 'checkbox';
      input.checked = !!plugin.settings[field.key];
      const slider = document.createElement('span');
      slider.className = 'slider';
      toggleLabel.appendChild(input);
      toggleLabel.appendChild(slider);
      row.appendChild(toggleLabel);
    } else {
      input = document.createElement('input');
      input.type = field.type === 'password' ? 'password' : 'text';
      input.className = 'select-input';
      input.value = plugin.settings[field.key] || '';
      if (field.type === 'password') {
        const reveal = buildRevealButton(input);
        row.appendChild(input);
        row.appendChild(reveal);
      }
    }

    input.dataset.key = field.key;
    input.classList.add('plugin-setting-input');

    if (field.type !== 'password' && field.type !== 'toggle')
      row.appendChild(input);

    if (field.action && PLUGIN_ACTION_HANDLERS[field.action]) {
      row.appendChild(PLUGIN_ACTION_HANDLERS[field.action](input));
    }

    div.appendChild(row);
    formEl.appendChild(div);
  });

  // Save handler
  const newSave = saveBtn.cloneNode(true);
  saveBtn.parentNode.replaceChild(newSave, saveBtn);
  newSave.addEventListener('click', async () => {
    // Validate coordinates field if present (weather plugin)
    const coordInput = formEl.querySelector('[data-key="coords"]');
    if (coordInput && !validateCoordinates(coordInput.value)) {
      const errorMessage = document.getElementById('error-message');
      errorMessage.textContent =
        'Invalid coordinates. Use lat,long format (e.g. 40.7128,-74.0060)';
      errorMessage.classList.add('show');
      newSave.disabled = true;
      setTimeout(() => {
        errorMessage.classList.remove('show');
        newSave.disabled = false;
      }, 3000);
      return;
    }

    const settings = {};
    formEl.querySelectorAll('.plugin-setting-input').forEach((el) => {
      settings[el.dataset.key] = el.type === 'checkbox' ? el.checked : el.value;
    });

    const requestDoc = buildResourceDocument('plugins', pluginId, { settings });
    try {
      await fetchJsonApi(buildApiUrl(`plugins/${pluginId}`), {
        method: 'PUT',
        body: JSON.stringify(requestDoc),
      });
    } catch (error) {
      reportError(error, {
        channel: 'form',
        fallback: 'Failed to save plugin settings.',
        disable: newSave,
      });
      return;
    }

    newSave.textContent = 'Saved!';
    setTimeout(() => {
      newSave.textContent = 'Save';
    }, 1500);

    const modal = document.getElementById('settings-modal');
    modal.dataset.changesSaved = 'true';
    const cancelBtn = document.getElementById('cancel-settings');
    cancelBtn.textContent = 'Reload Now';
    cancelBtn.classList.remove('btn-secondary');
    cancelBtn.classList.add('btn-primary');
  });

  showDetailView();
}

/**
 * Builds one preset table cell, editable for custom configs only.
 *
 * The value is set with `textContent`, so a config name or description is
 * never parsed as markup — these strings come back from the API and are
 * writable through PUT /configs/{id}.
 */
function buildPresetCell(config, field, value, isManaged) {
  const cell = document.createElement('td');
  cell.textContent = value;
  if (!isManaged) {
    cell.className = 'editable';
    cell.setAttribute('contenteditable', 'true');
    cell.dataset.id = config.id;
    cell.dataset.field = field;
  }
  return cell;
}

/** Builds the Status cell: a Default badge, or a Make default button. */
function buildPresetStatusCell(config) {
  const cell = document.createElement('td');
  if (config.is_active) {
    const badge = document.createElement('span');
    badge.className = 'badge-active';
    badge.textContent = 'Default';
    cell.appendChild(badge);
    return cell;
  }
  const activate = document.createElement('button');
  activate.className = 'btn btn-secondary btn-sm preset-activate-btn';
  activate.dataset.id = config.id;
  activate.textContent = 'Make default';
  cell.appendChild(activate);
  return cell;
}

/** Builds the Delete cell: a delete button, or a lock glyph with a reason. */
function buildPresetDeleteCell(config, isManaged) {
  const cell = document.createElement('td');

  if (!isManaged && !config.is_active) {
    const button = document.createElement('button');
    button.className =
      'btn btn-secondary btn-sm task-delete-btn preset-delete-btn';
    button.dataset.id = config.id;
    button.textContent = '\u00d7';
    button.setAttribute('aria-label', `Delete preset ${config.name}`);
    cell.appendChild(button);
    return cell;
  }

  const locked = document.createElement('span');
  locked.className = 'delete-disabled';
  locked.title = isManaged
    ? 'System-managed configs cannot be deleted'
    : 'The default config cannot be deleted';
  const icon = document.createElement('i');
  icon.className = 'iconoir-lock';
  locked.appendChild(icon);
  cell.appendChild(locked);
  return cell;
}

export async function loadPresets(page = 1) {
  presetPage = page;
  const body = document.getElementById('preset-list-body');
  const prev = document.getElementById('preset-page-prev');
  const next = document.getElementById('preset-page-next');
  const info = document.getElementById('preset-page-info');

  try {
    const doc = await fetchJsonApi(buildApiUrl(`configs?page[number]=${page}`));
    const { resources } = unwrapResourceList(doc);
    const configs = resources.map((r) => ({ id: r.id, ...r.attributes }));

    body.replaceChildren(
      ...configs.map((c) => {
        const isManaged = isPresetName(c.name);
        const row = document.createElement('tr');
        row.append(
          buildPresetCell(c, 'name', c.name, isManaged),
          buildPresetCell(c, 'description', c.description || '', isManaged),
          buildPresetStatusCell(c),
          buildPresetDeleteCell(c, isManaged),
        );
        return row;
      }),
    );

    body.querySelectorAll('.editable').forEach((cell) => {
      cell.dataset.original = cell.textContent.trim();
      const save = async () => {
        const value = cell.textContent.trim();
        if (value === cell.dataset.original) return;
        const id = cell.dataset.id;
        const field = cell.dataset.field;
        try {
          const getDoc = await fetchJsonApi(buildApiUrl(`configs/${id}`));
          const resource = unwrapResource(getDoc);
          if (!resource) return;
          const config = { id: resource.id, ...resource.attributes };
          config[field] = value;
          delete config.id;
          delete config.is_active;
          await fetchJsonApi(buildApiUrl(`configs/${id}`), {
            method: 'PUT',
            body: JSON.stringify(
              buildResourceDocument(
                'configs',
                id,
                config,
                configRelationships(resource),
              ),
            ),
          });
          cell.dataset.original = value;
          // The picker shows config names.
          loadConfigPicker();
        } catch (error) {
          // The cell holds the rejected text, so it has to go back to the last
          // value the server accepted or the row would misreport the config.
          cell.textContent = cell.dataset.original;
          reportError(error, {
            channel: 'form',
            fallback: 'Failed to save the change.',
          });
        }
      };
      cell.addEventListener('blur', save);
      cell.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          cell.blur();
        }
      });
    });

    body.querySelectorAll('.preset-activate-btn').forEach((btn) => {
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-inline"></span>';
        try {
          const configId = btn.dataset.id;
          // Fetch full config then send all attributes with is_active: true
          const getDoc = await fetchJsonApi(buildApiUrl(`configs/${configId}`));
          const resource = unwrapResource(getDoc);
          if (!resource) throw new Error('Config not found');
          const { id, is_active, ...attrs } = resource.attributes;
          await fetchJsonApi(buildApiUrl(`configs/${configId}`), {
            method: 'PUT',
            body: JSON.stringify(
              buildResourceDocument(
                'configs',
                configId,
                { ...attrs, is_active: true },
                configRelationships(resource),
              ),
            ),
          });
          location.reload();
        } catch (error) {
          btn.disabled = false;
          btn.textContent = 'Make default';
          reportError(error, {
            channel: 'action',
            fallback: 'Failed to make this config the default.',
          });
        }
      });
    });

    body.querySelectorAll('.preset-delete-btn').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          await fetchJsonApi(buildApiUrl(`configs/${btn.dataset.id}`), {
            method: 'DELETE',
          });
        } catch (error) {
          // Reloading here would redraw the same row and imply the delete
          // worked, so the list is left as-is on failure.
          reportError(error, {
            channel: 'action',
            fallback: 'Failed to delete the preset.',
          });
          return;
        }
        loadPresets(presetPage);
        // The picker may list, or even edit, the deleted config.
        loadConfigPicker();
      });
    });

    const pagination = doc.meta?.pagination || {};
    const totalPages =
      pagination.pages || Math.ceil((pagination.count || 0) / 5) || 1;
    info.textContent = `Page ${page} of ${totalPages}`;
    prev.disabled = !doc.links?.prev;
    next.disabled = !doc.links?.next;
  } catch (error) {
    reportError(error, {
      channel: 'view',
      fallback: 'Failed to load presets',
      target: body,
      colspan: 4,
    });
  }
}

export async function loadTasks(page = 1) {
  taskPage = page;
  const body = document.getElementById('task-list-body');
  const prev = document.getElementById('task-page-prev');
  const next = document.getElementById('task-page-next');
  const info = document.getElementById('task-page-info');

  try {
    const data = await fetchJsonApi(buildApiUrl(`tasks?page[number]=${page}`));

    body.replaceChildren(
      ...data.data.map((t) => {
        const { label, status, progress, created } = t.attributes;
        const row = document.createElement('tr');
        row.dataset.id = t.id;

        // textContent for every value: the label is server-supplied text,
        // not markup.
        const cells = [
          label,
          status,
          `${progress}%`,
          new Date(created).toLocaleString(),
        ];
        cells.forEach((text) => {
          const cell = document.createElement('td');
          cell.textContent = text;
          row.appendChild(cell);
        });

        const deleteCell = document.createElement('td');
        const deleteBtn = document.createElement('button');
        deleteBtn.className = 'btn btn-secondary btn-sm task-delete-btn';
        deleteBtn.dataset.id = t.id;
        deleteBtn.textContent = '\u00d7';
        deleteBtn.setAttribute('aria-label', `Delete task ${label}`);
        deleteCell.appendChild(deleteBtn);
        row.appendChild(deleteCell);

        return row;
      }),
    );

    body.querySelectorAll('.task-delete-btn').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          await fetchJsonApi(buildApiUrl(`tasks/${btn.dataset.id}`), {
            method: 'DELETE',
          });
        } catch (error) {
          // Same reasoning as preset delete: no reload on failure, or the row
          // reappears and looks like a successful delete that did not happen.
          reportError(error, {
            channel: 'action',
            fallback: 'Failed to delete the task.',
          });
          return;
        }
        loadTasks(taskPage);
      });
    });

    const totalPages = data.meta?.pagination?.pages || 1;
    const currentPage = data.meta?.pagination?.page || page;
    info.textContent = `Page ${currentPage} of ${totalPages}`;
    prev.disabled = !data.links?.prev;
    next.disabled = !data.links?.next;
  } catch (error) {
    reportError(error, {
      channel: 'view',
      fallback: 'Failed to load tasks',
      target: body,
      colspan: 5,
    });
  }
}

/*
 * Filters tab.
 *
 * Three views share the tab and swap like the Plugins list and detail views:
 * the filter list (with the filtering switch), one filter's detail, and the
 * rule editor. The detail and rule views share one Save/Back bar,
 * #filter-detail-actions, which is rebound whenever a view is shown.
 */

const FILTER_RULE_TYPE = 'tag_library_filter_rules';
const FILTER_NO_RULE_REASON = 'Add a rule before activating this filter';

let filterPage = 1;
let filterRulePage = 1;
let filterTagPage = 1;
/**
 * The picked config's filter choice: its filtering switch and the filter
 * it links. Read when the Filters tab loads and after each change.
 */
let pickedFilterChoice = { enabled: false, filterId: null };
// The filter open in the detail view, or null in create mode.
let filterDetail = null;
// The rule open in the rule editor ({ id, tagId }), or null when adding.
let filterRuleEdit = null;
let filterSelectedTagId = null;

/**
 * Shows one Filters view and the action bar that belongs to it.
 *
 * @param {'list'|'detail'|'rule'} view
 */
export function showFilterView(view) {
  const show = (id, visible) => {
    document.getElementById(id).style.display = visible ? '' : 'none';
  };
  show('filter-list-view', view === 'list');
  show('filter-detail-view', view === 'detail');
  show('filter-rule-view', view === 'rule');
  show('main-actions', view === 'list');
  show('filter-detail-actions', view !== 'list');
}

/** Marks settings as changed so closing the modal reloads the frame. */
function markChangesSaved() {
  const modal = document.getElementById('settings-modal');
  modal.dataset.changesSaved = 'true';
  const cancelBtn = document.getElementById('cancel-settings');
  cancelBtn.textContent = 'Reload Now';
  cancelBtn.classList.remove('btn-secondary');
  cancelBtn.classList.add('btn-primary');
}

/**
 * Rebinds a Save/Back bar. Replacing the buttons drops the listeners of the
 * previous view, as the plugin detail view does. The Filters tab and the
 * Frames tab each have a bar of their own.
 *
 * @param {string} saveId - id of the Save button
 * @param {string} backId - id of the Back button
 * @param {(saveBtn: HTMLButtonElement) => void} onSave
 * @param {() => void} onBack
 * @returns {HTMLButtonElement} The new Save button
 */
function bindDetailActions(saveId, backId, onSave, onBack) {
  const saveBtn = document.getElementById(saveId);
  const backBtn = document.getElementById(backId);
  const newSave = saveBtn.cloneNode(true);
  const newBack = backBtn.cloneNode(true);
  saveBtn.parentNode.replaceChild(newSave, saveBtn);
  backBtn.parentNode.replaceChild(newBack, backBtn);
  newSave.addEventListener('click', () => onSave(newSave));
  newBack.addEventListener('click', onBack);
  newSave.disabled = false;
  newSave.textContent = 'Save';
  return newSave;
}

/** Display text for a tag resource: its first-seen form, else its value. */
function filterTagLabel(tag) {
  return tag?.attributes?.display_value || tag?.attributes?.value || '';
}

/** @returns {{enabled: boolean, filterId: string|null}} */
function filterChoiceOf(resource) {
  return {
    enabled: Boolean(resource.attributes?.library_filter_enabled),
    filterId: resource.relationships?.library_filter?.data?.id ?? null,
  };
}

/**
 * Changes the picked config's filtering switch or linked filter with a
 * complete PUT that sends its other settings back as they are. A preset
 * takes this change without a copy: a filter choice only picks photos.
 *
 * @param {{enabled?: boolean, filterId?: string|null}} change
 */
async function saveFilterChoice(change) {
  const configId = editedConfigId();
  const resource = unwrapResource(
    await fetchJsonApi(buildApiUrl(`configs/${configId}`)),
  );
  if (!resource) throw new Error('Config not found');
  const choice = { ...filterChoiceOf(resource), ...change };
  await fetchJsonApi(buildApiUrl(`configs/${configId}`), {
    method: 'PUT',
    body: JSON.stringify(
      buildResourceDocument(
        'configs',
        configId,
        { ...resource.attributes, library_filter_enabled: choice.enabled },
        {
          library_filter: {
            data: choice.filterId
              ? { type: 'library_filters', id: choice.filterId }
              : null,
          },
        },
      ),
    ),
  });
  pickedFilterChoice = choice;
}

/** Loads the picked config's filtering switch and linked filter. */
export async function loadFilterSettings() {
  const toggleInput = document.getElementById('filter-enabled-toggle');
  const item = document.getElementById('filter-switch-item');
  toggleInput.disabled = true;

  try {
    const resource = unwrapResource(
      await fetchJsonApi(buildApiUrl(`configs/${editedConfigId()}`)),
    );
    if (!resource) throw new Error('Config missing');
    pickedFilterChoice = filterChoiceOf(resource);
    toggleInput.checked = pickedFilterChoice.enabled;
    toggleInput.disabled = false;
    clearViewPlaceholder(item);
  } catch (error) {
    reportError(error, {
      channel: 'view',
      fallback: 'Failed to load the filtering setting',
      target: item,
    });
  }
}

/** Saves the filtering switch as soon as it changes; reverts on failure. */
async function saveFilteringSwitch(toggleInput) {
  const enabled = toggleInput.checked;
  toggleInput.disabled = true;
  try {
    await saveFilterChoice({ enabled });
    markChangesSaved();
  } catch (error) {
    toggleInput.checked = !enabled;
    reportError(error, {
      channel: 'action',
      fallback: 'Failed to change filtering.',
    });
  } finally {
    toggleInput.disabled = false;
  }
}

/** @returns {boolean} whether the picked config links this filter */
function linkedToPickedConfig(filter) {
  return filter.id === pickedFilterChoice.filterId;
}

/**
 * Builds the Status cell: Active badge when the picked config links the
 * filter, or an Activate button that links it.
 */
function buildFilterStatusCell(filter) {
  const cell = document.createElement('td');
  if (linkedToPickedConfig(filter)) {
    const badge = document.createElement('span');
    badge.className = 'badge-active';
    badge.textContent = 'Active';
    cell.appendChild(badge);
    return cell;
  }

  const activate = document.createElement('button');
  activate.type = 'button';
  activate.className = 'btn btn-secondary btn-sm filter-activate-btn';
  activate.textContent = 'Activate';
  activate.setAttribute('aria-label', `Activate filter ${filter.name}`);
  if (filter.ruleCount === 0) {
    activate.disabled = true;
    activate.title = FILTER_NO_RULE_REASON;
  }
  activate.addEventListener('click', async () => {
    activate.disabled = true;
    activate.innerHTML = '<span class="spinner-inline"></span>';
    try {
      await saveFilterChoice({ filterId: filter.id });
    } catch (error) {
      activate.disabled = false;
      activate.textContent = 'Activate';
      reportError(error, {
        channel: 'action',
        fallback: 'Failed to activate the filter.',
      });
      return;
    }
    markChangesSaved();
    loadFilters(filterPage);
  });
  cell.appendChild(activate);
  return cell;
}

/** Builds the Actions cell: Edit, plus Delete or a lock on the active filter. */
function buildFilterActionsCell(filter) {
  const cell = document.createElement('td');
  const wrap = document.createElement('div');
  wrap.className = 'filter-row-actions';

  const edit = document.createElement('button');
  edit.type = 'button';
  edit.className = 'btn btn-secondary btn-sm filter-edit-btn';
  edit.textContent = 'Edit';
  edit.setAttribute('aria-label', `Edit filter ${filter.name}`);
  edit.addEventListener('click', () => openFilterDetail(filter.id));
  wrap.appendChild(edit);

  if (linkedToPickedConfig(filter)) {
    const locked = document.createElement('span');
    locked.className = 'delete-disabled';
    locked.title = 'Active filter cannot be deleted';
    const icon = document.createElement('i');
    icon.className = 'iconoir-lock';
    locked.appendChild(icon);
    wrap.appendChild(locked);
  } else {
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className =
      'btn btn-secondary btn-sm task-delete-btn filter-delete-btn';
    remove.textContent = '\u00d7';
    remove.setAttribute('aria-label', `Delete filter ${filter.name}`);
    remove.addEventListener('click', async () => {
      try {
        await fetchJsonApi(buildApiUrl(`library_filters/${filter.id}`), {
          method: 'DELETE',
        });
      } catch (error) {
        // No reload on failure: the redrawn row would look like a delete
        // that did not happen, as with presets and tasks.
        reportError(error, {
          channel: 'action',
          fallback: 'Failed to delete the filter.',
        });
        return;
      }
      markChangesSaved();
      loadFilters(filterPage);
    });
    wrap.appendChild(remove);
  }

  cell.appendChild(wrap);
  return cell;
}

/** Builds one filter-list row. Text goes in through textContent only. */
function buildFilterRow(filter) {
  const row = document.createElement('tr');
  const name = document.createElement('td');
  name.textContent = filter.name;
  const description = document.createElement('td');
  description.textContent = filter.description || '';
  const rules = document.createElement('td');
  rules.textContent = String(filter.ruleCount);
  row.append(
    name,
    description,
    rules,
    buildFilterStatusCell(filter),
    buildFilterActionsCell(filter),
  );
  return row;
}

/** Loads one page of the filter list and shows the list view. */
export async function loadFilters(page = 1) {
  filterPage = page;
  showFilterView('list');
  const body = document.getElementById('filter-list-body');
  const prev = document.getElementById('filter-page-prev');
  const next = document.getElementById('filter-page-next');
  const info = document.getElementById('filter-page-info');

  try {
    const doc = await fetchJsonApi(
      buildApiUrl(`library_filters?page[number]=${page}`),
    );
    const { resources, meta, links } = unwrapResourceList(doc);
    body.replaceChildren(
      ...resources.map((r) =>
        buildFilterRow({
          id: r.id,
          ...r.attributes,
          ruleCount: r.relationships?.rules?.data?.length || 0,
        }),
      ),
    );
    const totalPages = meta.pagination?.pages || 1;
    info.textContent = `Page ${page} of ${totalPages}`;
    prev.disabled = !links.prev;
    next.disabled = !links.next;
  } catch (error) {
    reportError(error, {
      channel: 'view',
      fallback: 'Failed to load filters',
      target: body,
      colspan: 5,
    });
  }
}

/**
 * Enables the Active toggle only while the filter has rules. With no rules
 * it is also unchecked: the server deactivates a filter that loses its last
 * rule, and rejects activating one that has none.
 */
function setFilterActiveAvailability(ruleCount) {
  const active = document.getElementById('filter-active');
  active.disabled = ruleCount === 0;
  if (ruleCount === 0) active.checked = false;
}

/** Fills the detail view from a library_filters resource. */
function applyFilterDetail(resource) {
  filterDetail = {
    id: resource.id,
    ...resource.attributes,
    ruleCount: resource.relationships?.rules?.data?.length || 0,
  };
  document.getElementById('filter-detail-title').textContent =
    filterDetail.name;
  document.getElementById('filter-name').value = filterDetail.name;
  document.getElementById('filter-description').value =
    filterDetail.description || '';
  document.getElementById('filter-active').checked =
    linkedToPickedConfig(filterDetail);
  setFilterActiveAvailability(filterDetail.ruleCount);
  document.getElementById('filter-detail-form').style.display = '';
  document.getElementById('filter-rules-section').style.display = '';
}

/** Binds the shared bar for the detail view and shows the detail view. */
function showFilterDetailView() {
  bindDetailActions(
    'filter-detail-save',
    'filter-detail-back',
    saveFilter,
    () => loadFilters(filterPage),
  );
  showFilterView('detail');
}

/**
 * Opens the detail view for a filter, or in create mode for null.
 *
 * @param {string|null} filterId
 */
export async function openFilterDetail(filterId = null) {
  const detailView = document.getElementById('filter-detail-view');
  const form = document.getElementById('filter-detail-form');
  const rulesSection = document.getElementById('filter-rules-section');
  clearViewPlaceholder(detailView);
  showFilterDetailView();

  if (filterId === null) {
    filterDetail = null;
    document.getElementById('filter-detail-title').textContent = 'New Filter';
    document.getElementById('filter-name').value = '';
    document.getElementById('filter-description').value = '';
    document.getElementById('filter-active').checked = false;
    setFilterActiveAvailability(0);
    form.style.display = '';
    rulesSection.style.display = 'none';
    return;
  }

  let resource;
  try {
    const doc = await fetchJsonApi(buildApiUrl(`library_filters/${filterId}`));
    resource = unwrapResource(doc);
    if (!resource) throw new Error('Library filter not found');
  } catch (error) {
    filterDetail = null;
    document.getElementById('filter-detail-title').textContent = '';
    form.style.display = 'none';
    rulesSection.style.display = 'none';
    // Nothing to save without the filter; Back still works.
    document.getElementById('filter-detail-save').disabled = true;
    reportError(error, {
      channel: 'view',
      fallback: 'Failed to load the filter.',
      target: detailView,
    });
    return;
  }

  applyFilterDetail(resource);
  await loadFilterRules(1);
}

/** Saves the detail view: POST in create mode, full PUT otherwise. */
/**
 * Saves the filter detail view.
 *
 * shortcut: this is two requests with no rollback: the filter PUT (name,
 * description) and, when the Active box changed, the picked config's PUT.
 * If the second fails, the first is already stored and the form shows the
 * error. Upgrade to one server-side step if partial saves show up.
 */
async function saveFilter(saveBtn) {
  const creating = filterDetail === null;
  const wantLinked = document.getElementById('filter-active').checked;
  // is_active on a filter means "the active config links it". The Active
  // box here means "the picked config links it", so the filter keeps its
  // is_active, and the picked config's link is changed below.
  const attributes = {
    name: document.getElementById('filter-name').value.trim(),
    description: document.getElementById('filter-description').value.trim(),
    is_active: creating ? false : Boolean(filterDetail.is_active),
  };
  const path = creating
    ? 'library_filters'
    : `library_filters/${filterDetail.id}`;

  let resource;
  try {
    const doc = await fetchJsonApi(buildApiUrl(path), {
      method: creating ? 'POST' : 'PUT',
      body: JSON.stringify(
        buildResourceDocument(
          'library_filters',
          creating ? null : filterDetail.id,
          attributes,
        ),
      ),
    });
    resource = unwrapResource(doc);
    if (!creating && wantLinked !== linkedToPickedConfig(resource)) {
      await saveFilterChoice({
        filterId: wantLinked ? resource.id : null,
      });
    }
  } catch (error) {
    reportError(error, {
      channel: 'form',
      fallback: 'Failed to save the filter.',
      disable: saveBtn,
    });
    return;
  }

  markChangesSaved();
  applyFilterDetail(resource);
  saveBtn.textContent = 'Saved!';
  setTimeout(() => {
    saveBtn.textContent = 'Save';
  }, 1500);
  if (creating) {
    await loadFilterRules(1);
  }
}

/** Builds one rule row with Edit and Delete controls. */
function buildFilterRuleRow(rule) {
  const row = document.createElement('tr');
  const tag = document.createElement('td');
  tag.textContent = rule.tagName;

  const actions = document.createElement('td');
  const wrap = document.createElement('div');
  wrap.className = 'filter-row-actions';

  const edit = document.createElement('button');
  edit.type = 'button';
  edit.className = 'btn btn-secondary btn-sm filter-rule-edit-btn';
  edit.textContent = 'Edit';
  edit.setAttribute('aria-label', `Edit rule ${rule.tagName}`);
  edit.addEventListener('click', () => openRuleEditor(rule));

  const remove = document.createElement('button');
  remove.type = 'button';
  remove.className =
    'btn btn-secondary btn-sm task-delete-btn filter-rule-delete-btn';
  remove.textContent = '\u00d7';
  remove.setAttribute('aria-label', `Delete rule ${rule.tagName}`);
  remove.addEventListener('click', async () => {
    try {
      await fetchJsonApi(buildApiUrl(`library_filter_rules/${rule.id}`), {
        method: 'DELETE',
      });
    } catch (error) {
      reportError(error, {
        channel: 'action',
        fallback: 'Failed to delete the rule.',
      });
      return;
    }
    markChangesSaved();
    loadFilterRules(filterRulePage);
  });

  wrap.append(edit, remove);
  actions.appendChild(wrap);
  row.append(tag, actions);
  return row;
}

/**
 * Loads one page of the open filter's rules, with each rule's tag name.
 * The rule count from the response keeps the Active toggle in step.
 */
async function loadFilterRules(page = 1) {
  filterRulePage = page;
  const body = document.getElementById('filter-rule-list-body');
  const prev = document.getElementById('filter-rule-page-prev');
  const next = document.getElementById('filter-rule-page-next');
  const info = document.getElementById('filter-rule-page-info');

  try {
    const doc = await fetchJsonApi(
      buildApiUrl(
        `library_filter_rules?filter[library_filter]=${filterDetail.id}&page[number]=${page}`,
      ),
    );
    const { resources, meta, links } = unwrapResourceList(doc);
    const rules = await Promise.all(
      resources.map(async (r) => {
        const tagId = r.relationships?.tag?.data?.id;
        const tagDoc = await fetchJsonApi(buildApiUrl(`tags/${tagId}`));
        return {
          id: r.id,
          tagId,
          tagName: filterTagLabel(unwrapResource(tagDoc)),
        };
      }),
    );
    body.replaceChildren(...rules.map(buildFilterRuleRow));

    const count = meta.pagination?.count ?? rules.length;
    filterDetail.ruleCount = count;
    setFilterActiveAvailability(count);
    info.textContent = `Page ${page} of ${meta.pagination?.pages || 1}`;
    prev.disabled = !links.prev;
    next.disabled = !links.next;
  } catch (error) {
    reportError(error, {
      channel: 'view',
      fallback: 'Failed to load rules',
      target: body,
      colspan: 2,
    });
  }
}

/** Builds one tag-picker row: a radio with the tag name, and its photo count. */
function buildFilterTagRow(tag) {
  const row = document.createElement('tr');

  const nameCell = document.createElement('td');
  const option = document.createElement('label');
  option.className = 'filter-tag-option';
  const radio = document.createElement('input');
  radio.type = 'radio';
  radio.name = 'filter-tag';
  radio.className = 'filter-tag-radio';
  radio.value = tag.id;
  radio.checked = tag.id === filterSelectedTagId;
  radio.addEventListener('change', () => {
    filterSelectedTagId = tag.id;
    document.getElementById('filter-detail-save').disabled = false;
  });
  const text = document.createElement('span');
  text.textContent = filterTagLabel(tag);
  option.append(radio, text);
  nameCell.appendChild(option);

  const usage = document.createElement('td');
  usage.textContent = String(tag.attributes.usage_count ?? 0);

  row.append(nameCell, usage);
  return row;
}

/** Loads one page of tags into the picker. */
async function loadTagPage(page = 1) {
  filterTagPage = page;
  const view = document.getElementById('filter-rule-view');
  const body = document.getElementById('filter-tag-list-body');
  const empty = document.getElementById('filter-tag-empty');
  const table = document.getElementById('filter-tag-table');
  const prev = document.getElementById('filter-tag-page-prev');
  const next = document.getElementById('filter-tag-page-next');
  const info = document.getElementById('filter-tag-page-info');
  view.setAttribute('aria-busy', 'true');

  try {
    const doc = await fetchJsonApi(buildApiUrl(`tags?page[number]=${page}`));
    const { resources, meta, links } = unwrapResourceList(doc);
    const noTags = (meta.pagination?.count ?? resources.length) === 0;
    empty.style.display = noTags ? '' : 'none';
    table.style.display = noTags ? 'none' : '';
    if (noTags) {
      document.getElementById('filter-detail-save').disabled = true;
    }
    body.replaceChildren(...resources.map(buildFilterTagRow));
    info.textContent = `Page ${page} of ${meta.pagination?.pages || 1}`;
    prev.disabled = !links.prev;
    next.disabled = !links.next;
  } catch (error) {
    empty.style.display = 'none';
    table.style.display = '';
    document.getElementById('filter-detail-save').disabled = true;
    reportError(error, {
      channel: 'view',
      fallback: 'Failed to load tags',
      target: body,
      colspan: 2,
    });
  } finally {
    view.removeAttribute('aria-busy');
  }
}

/**
 * Opens the rule editor to add a rule (null) or change an existing rule's tag.
 *
 * @param {{id: string, tagId: string}|null} rule
 */
export async function openRuleEditor(rule = null) {
  filterRuleEdit = rule;
  filterSelectedTagId = rule ? rule.tagId : null;
  document.getElementById('filter-rule-title').textContent = rule
    ? 'Edit Rule'
    : 'Add Rule';
  const saveBtn = bindDetailActions(
    'filter-detail-save',
    'filter-detail-back',
    saveRule,
    showFilterDetailView,
  );
  saveBtn.disabled = filterSelectedTagId === null;
  showFilterView('rule');
  await loadTagPage(1);
}

/** Saves the rule editor: POST to add, full PUT to change the tag. */
async function saveRule(saveBtn) {
  const editing = filterRuleEdit !== null;
  const relationships = {
    library_filter: { data: { type: 'library_filters', id: filterDetail.id } },
    tag: { data: { type: 'tags', id: filterSelectedTagId } },
  };
  const path = editing
    ? `library_filter_rules/${filterRuleEdit.id}`
    : 'library_filter_rules';

  try {
    await fetchJsonApi(buildApiUrl(path), {
      method: editing ? 'PUT' : 'POST',
      body: JSON.stringify(
        buildResourceDocument(
          FILTER_RULE_TYPE,
          editing ? filterRuleEdit.id : null,
          {},
          relationships,
        ),
      ),
    });
  } catch (error) {
    reportError(error, {
      channel: 'form',
      fallback: 'Failed to save the rule.',
      disable: saveBtn,
    });
    return;
  }

  markChangesSaved();
  showFilterDetailView();
  await loadFilterRules(filterRulePage);
}

/*
 * Frames tab.
 *
 * Two list views share the tab, Frames and Groups, and a switch above them
 * moves between the two. Each list opens a form: one frame's details, or one
 * group (new or existing). The two forms share one Save/Back bar,
 * #frames-detail-actions, which is rebound whenever a form is shown.
 *
 * A frame joins or leaves a group only through its own Group field. The
 * group form shows how many frames the group has but cannot add or remove
 * one.
 */

/**
 * The flags a device type starts with. The edit form fills them in when the
 * owner picks a device type. This is a copy of FLAG_DEFAULTS in
 * services/frame_service.py, so change the two together. The server stores
 * the flags it is sent and never resets them, so this form is the only place
 * the defaults apply.
 */
export const FRAME_FLAG_DEFAULTS = {
  phone: { keepAwake: true, touchEnabled: true },
  tablet: { keepAwake: true, touchEnabled: true },
  desktop: { keepAwake: true, touchEnabled: true },
  tv: { keepAwake: true, touchEnabled: false },
  unknown: { keepAwake: true, touchEnabled: true },
};

/** How each health value the API reports reads in the list, and its class. */
const FRAME_HEALTH = {
  ok: {
    label: 'OK',
    className: 'frame-health-ok',
    title: 'Seen recently and showing photos',
  },
  stale: {
    label: 'Stale',
    className: 'frame-health-stale',
    title: 'Not seen for a while. The page may be closed or the device off',
  },
  asleep: {
    label: 'Asleep',
    className: 'frame-health-asleep',
    title: 'Seen recently, but its page is hidden',
  },
};

let framePage = 1;
let groupPage = 1;
// The frame open in its form, or null when none is.
let frameEdit = null;
// The group open in its form, or null in create mode.
let groupEdit = null;
// The group and the delete button waiting on the delete confirmation.
let groupToDelete = null;
let groupDeleteTrigger = null;
// The configs the open group form lists, so a save can fill the form again.
let groupFormConfigs = [];
/**
 * Counts view changes in the Frames tab. A list or form load takes the number
 * its view got; when an answer arrives after another view was shown, it is
 * dropped, so a slow older answer never overwrites a newer one. The same
 * idea as pickToken for the config picker.
 */
let framesViewToken = 0;

/**
 * Shows one view of the Frames tab and the action bar that belongs to it.
 * The lists keep the page's Save Changes bar, as the Presets tab does; the
 * forms swap it for their own Save/Back bar.
 *
 * @param {'frames'|'groups'|'frame-edit'|'group-edit'} view
 */
export function showFramesView(view) {
  const show = (id, visible) => {
    document.getElementById(id).style.display = visible ? '' : 'none';
  };
  framesViewToken += 1;
  const listing = view === 'frames' || view === 'groups';
  show('frames-view-switch', listing);
  show('frame-list-view', view === 'frames');
  show('group-list-view', view === 'groups');
  show('frame-detail-view', view === 'frame-edit');
  show('group-detail-view', view === 'group-edit');
  show('main-actions', listing);
  show('frames-detail-actions', !listing);
  [
    ['frames-view-frames', 'frames'],
    ['frames-view-groups', 'groups'],
  ].forEach(([id, name]) => {
    const button = document.getElementById(id);
    const selected = listing && view === name;
    button.setAttribute('aria-pressed', String(selected));
    button.classList.toggle('btn-primary', selected);
    button.classList.toggle('btn-secondary', !selected);
  });
  hideGroupDeleteConfirm();
}

/** Builds a table cell holding text. Text goes in through textContent only. */
function buildTextCell(text) {
  const cell = document.createElement('td');
  cell.textContent = text;
  return cell;
}

/**
 * Builds a button that opens a form or starts an action on one row.
 *
 * @param {string} text - the visible label
 * @param {string} label - the accessible name, which names the row
 * @param {string} className - classes after "btn btn-secondary btn-sm"
 * @param {() => void} onClick
 */
function buildRowButton(text, label, className, onClick) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = `btn btn-secondary btn-sm ${className}`;
  button.textContent = text;
  button.setAttribute('aria-label', label);
  button.addEventListener('click', onClick);
  return button;
}

/** Wraps row buttons in the Actions cell. */
function buildActionsCell(...buttons) {
  const cell = document.createElement('td');
  const wrap = document.createElement('div');
  wrap.className = 'frames-row-actions';
  wrap.append(...buttons);
  cell.appendChild(wrap);
  return cell;
}

/**
 * Turns the paging buttons of a list off while it loads, so a second click
 * cannot start a second load.
 */
function holdPaging(prefix) {
  document.getElementById(`${prefix}-page-prev`).disabled = true;
  document.getElementById(`${prefix}-page-next`).disabled = true;
}

/**
 * Turns Prev back on after a failed load of a later page, so the owner can go
 * back. Next stays off: the page it would open was not read.
 */
function releasePagingAfterFailure(prefix, page) {
  document.getElementById(`${prefix}-page-prev`).disabled = page <= 1;
}

/** Fills the pagination controls under a list from a list document. */
function showPagination(prefix, page, meta, links) {
  document.getElementById(`${prefix}-page-info`).textContent =
    `Page ${page} of ${meta.pagination?.pages || 1}`;
  document.getElementById(`${prefix}-page-prev`).disabled = !links.prev;
  document.getElementById(`${prefix}-page-next`).disabled = !links.next;
}

/**
 * Reads the group names, keyed by group id, so the frame list can name each
 * frame's group.
 *
 * @returns {Promise<Map<string, string>|null>} null when the read failed
 */
async function readGroupNames() {
  try {
    const groups = await readAllPages('frame_groups');
    return new Map(groups.map((g) => [g.id, g.attributes?.name || g.id]));
  } catch (error) {
    reportError(error, { channel: 'silent', fallback: 'Group list failed.' });
    return null;
  }
}

/**
 * Reads one frame's status: its health and when it was last seen. The
 * status list is filtered to the frame, so each row costs one read.
 *
 * @returns {Promise<object|null>} the status attributes, or null when the
 *   read failed or the frame has no status
 */
async function readFrameStatus(frameId) {
  try {
    const { resources } = unwrapResourceList(
      await fetchJsonApi(
        buildApiUrl(
          `frame_statuses?filter[frame]=${encodeURIComponent(frameId)}`,
        ),
      ),
    );
    return resources[0]?.attributes ?? null;
  } catch (error) {
    reportError(error, {
      channel: 'silent',
      fallback: 'Frame status failed.',
    });
    return null;
  }
}

/** Builds the Health cell: a worded mark, or a dash when it is not known. */
function buildHealthCell(status) {
  const cell = document.createElement('td');
  const health = FRAME_HEALTH[status?.health];
  if (!health) {
    cell.textContent = '\u2014';
    return cell;
  }
  const mark = document.createElement('span');
  mark.classList.add('frame-health', health.className);
  mark.textContent = health.label;
  mark.title = health.title;
  cell.appendChild(mark);
  return cell;
}

/** Builds one frame-list row. */
function buildFrameRow(frame, groupNames, status) {
  const row = document.createElement('tr');
  const groupId = frame.relationships?.group?.data?.id ?? null;
  let groupText = 'None';
  if (groupId !== null) {
    groupText = groupNames?.get(groupId) ?? 'Unknown group';
  }
  let lastSeen = '\u2014';
  if (status) {
    lastSeen = status.last_seen
      ? new Date(status.last_seen).toLocaleString()
      : 'Never';
  }
  const name = frame.attributes?.name || frame.id;
  row.append(
    buildTextCell(name),
    buildTextCell(groupText),
    buildHealthCell(status),
    buildTextCell(lastSeen),
    buildActionsCell(
      buildRowButton('Edit', `Edit frame ${name}`, 'frame-edit-btn', () =>
        openFrameEdit(frame.id),
      ),
    ),
  );
  return row;
}

/** Loads one page of frames, each with its health, and shows the list. */
export async function loadFrames(page = 1) {
  framePage = page;
  showFramesView('frames');
  const token = framesViewToken;
  holdPaging('frame');
  const body = document.getElementById('frame-list-body');
  try {
    const { resources, meta, links } = unwrapResourceList(
      await fetchJsonApi(buildApiUrl(`frames?page[number]=${page}`)),
    );
    const [groupNames, statuses] = await Promise.all([
      readGroupNames(),
      Promise.all(resources.map((frame) => readFrameStatus(frame.id))),
    ]);
    if (token !== framesViewToken) return;
    body.replaceChildren(
      ...resources.map((frame, i) =>
        buildFrameRow(frame, groupNames, statuses[i]),
      ),
    );
    showPagination('frame', page, meta, links);
  } catch (error) {
    if (token !== framesViewToken) return;
    releasePagingAfterFailure('frame', page);
    reportError(error, {
      channel: 'view',
      fallback: 'Failed to load frames',
      target: body,
      colspan: 5,
    });
  }
}

/**
 * Fills the Group field: no group, then every group.
 *
 * @param {object[]} groups - frame_groups resources
 * @param {string|null} selectedId - the frame's group id
 */
function fillGroupOptions(groups, selectedId) {
  const none = document.createElement('option');
  none.value = '';
  none.textContent = 'None (shows the default config)';
  const select = document.getElementById('frame-group');
  select.replaceChildren(
    none,
    ...groups.map((group) => {
      const option = document.createElement('option');
      option.value = group.id;
      option.textContent = group.attributes?.name || group.id;
      return option;
    }),
  );
  // A group the list did not return (it was cut off) must not read as None:
  // Save would then ungroup the frame. Keep its id on a disabled option.
  if (selectedId && !groups.some((group) => group.id === selectedId)) {
    const unknown = document.createElement('option');
    unknown.value = selectedId;
    unknown.textContent = 'Unknown group';
    unknown.disabled = true;
    select.append(unknown);
  }
  select.value = selectedId ?? '';
}

/** Sets both flag boxes to the defaults of a device type. */
export function applyFrameFlagDefaults(deviceType) {
  const defaults = FRAME_FLAG_DEFAULTS[deviceType];
  if (!defaults) return;
  document.getElementById('frame-keep-awake').checked = defaults.keepAwake;
  document.getElementById('frame-touch-enabled').checked =
    defaults.touchEnabled;
}

/** Fills the frame form from a frames resource. */
function applyFrameDetail(resource) {
  frameEdit = resource;
  const attributes = resource.attributes || {};
  document.getElementById('frame-detail-title').textContent =
    attributes.name || '';
  document.getElementById('frame-name').value = attributes.name || '';
  document.getElementById('frame-description').value =
    attributes.description || '';
  document.getElementById('frame-device-type').value =
    attributes.device_type || 'unknown';
  document.getElementById('frame-keep-awake').checked =
    attributes.keep_awake !== false;
  document.getElementById('frame-touch-enabled').checked =
    attributes.touch_enabled !== false;
}

/** Opens the form for one frame. */
export async function openFrameEdit(frameId) {
  const view = document.getElementById('frame-detail-view');
  const form = document.getElementById('frame-detail-form');
  clearViewPlaceholder(view);
  const saveBtn = bindDetailActions(
    'frames-detail-save',
    'frames-detail-back',
    saveFrame,
    () => loadFrames(framePage),
  );
  showFramesView('frame-edit');
  const token = framesViewToken;
  frameEdit = null;
  form.style.display = '';

  let resource;
  let groups;
  try {
    [resource, groups] = await Promise.all([
      fetchJsonApi(buildApiUrl(`frames/${encodeURIComponent(frameId)}`)).then(
        unwrapResource,
      ),
      readAllPages('frame_groups'),
    ]);
    if (!resource) throw new Error('Frame not found');
  } catch (error) {
    if (token !== framesViewToken) return;
    document.getElementById('frame-detail-title').textContent = '';
    form.style.display = 'none';
    // Nothing to save without the frame; Back still works.
    saveBtn.disabled = true;
    reportError(error, {
      channel: 'view',
      fallback: 'Failed to load the frame.',
      target: view,
    });
    return;
  }
  if (token !== framesViewToken) return;
  applyFrameDetail(resource);
  fillGroupOptions(groups, resource.relationships?.group?.data?.id ?? null);
}

/** Saves the frame form with a complete PUT. */
async function saveFrame(saveBtn) {
  if (!frameEdit) return;
  const groupId = document.getElementById('frame-group').value;
  const attributes = {
    name: document.getElementById('frame-name').value.trim(),
    description: document.getElementById('frame-description').value.trim(),
    device_type: document.getElementById('frame-device-type').value,
    keep_awake: document.getElementById('frame-keep-awake').checked,
    touch_enabled: document.getElementById('frame-touch-enabled').checked,
  };
  let resource;
  try {
    resource = unwrapResource(
      await fetchJsonApi(buildApiUrl(`frames/${frameEdit.id}`), {
        method: 'PUT',
        body: JSON.stringify(
          buildResourceDocument('frames', frameEdit.id, attributes, {
            group: {
              data: groupId ? { type: 'frame_groups', id: groupId } : null,
            },
          }),
        ),
      }),
    );
  } catch (error) {
    reportError(error, {
      channel: 'form',
      fallback: 'Failed to save the frame.',
      disable: saveBtn,
    });
    return;
  }
  markChangesSaved();
  if (resource) applyFrameDetail(resource);
  saveBtn.textContent = 'Saved!';
  setTimeout(() => {
    saveBtn.textContent = 'Save';
  }, 1500);
}

/** Reads the configs, which the group list and form name. */
function readConfigs() {
  return readAllPages('configs');
}

/** Builds one group-list row. */
function buildGroupRow(group, configs) {
  const row = document.createElement('tr');
  const name = group.attributes?.name || group.id;
  const configId = group.relationships?.config?.data?.id ?? null;
  const config = configs?.find((c) => c.id === configId);
  let configText = 'Unknown config';
  if (config) {
    configText = config.attributes?.name || config.id;
    if (config.attributes?.is_active) configText += ' (default)';
  }
  const frameCount = group.relationships?.frames?.data?.length || 0;
  const remove = buildRowButton(
    '\u00d7',
    `Delete group ${name}`,
    'task-delete-btn group-delete-btn',
    () => askDeleteGroup(group, name, remove),
  );
  row.append(
    buildTextCell(name),
    buildTextCell(configText),
    buildTextCell(String(frameCount)),
    buildActionsCell(
      buildRowButton('Edit', `Edit group ${name}`, 'group-edit-btn', () =>
        openGroupEdit(group.id),
      ),
      remove,
    ),
  );
  return row;
}

/** Loads one page of groups and shows the list. */
export async function loadGroups(page = 1) {
  groupPage = page;
  showFramesView('groups');
  const token = framesViewToken;
  holdPaging('group');
  const body = document.getElementById('group-list-body');
  try {
    const { resources, meta, links } = unwrapResourceList(
      await fetchJsonApi(buildApiUrl(`frame_groups?page[number]=${page}`)),
    );
    let configs = null;
    try {
      configs = await readConfigs();
    } catch (error) {
      reportError(error, {
        channel: 'silent',
        fallback: 'Config list failed.',
      });
    }
    if (token !== framesViewToken) return;
    body.replaceChildren(
      ...resources.map((group) => buildGroupRow(group, configs)),
    );
    showPagination('group', page, meta, links);
  } catch (error) {
    if (token !== framesViewToken) return;
    // The last group of the last page was deleted, so the page is past the
    // end and the server answers 404 (invalid page): show the page before.
    if (error?.status === 404 && page > 1) {
      await loadGroups(page - 1);
      return;
    }
    releasePagingAfterFailure('group', page);
    reportError(error, {
      channel: 'view',
      fallback: 'Failed to load groups',
      target: body,
      colspan: 4,
    });
  }
}

/** Hides the delete confirmation and forgets the group it asked about. */
function hideGroupDeleteConfirm() {
  groupToDelete = null;
  groupDeleteTrigger = null;
  const confirmBox = document.getElementById('group-delete-confirm');
  if (confirmBox) confirmBox.hidden = true;
}

/**
 * Asks before a group is deleted. Its frames move to the default config, so
 * the text says that, and nothing is sent until the owner agrees.
 */
function askDeleteGroup(group, name, trigger) {
  groupToDelete = group;
  groupDeleteTrigger = trigger;
  document.getElementById('group-delete-confirm-text').textContent =
    `Delete the group ${name}? Its frames move to the default config.`;
  document.getElementById('group-delete-confirm').hidden = false;
  // The safe answer has focus, so Enter alone cannot delete.
  document.getElementById('group-delete-confirm-no').focus();
}

/** Sends the delete the owner agreed to. */
async function deleteGroup() {
  const group = groupToDelete;
  if (!group) return;
  hideGroupDeleteConfirm();
  const token = framesViewToken;
  try {
    await fetchJsonApi(buildApiUrl(`frame_groups/${group.id}`), {
      method: 'DELETE',
    });
  } catch (error) {
    // No reload on failure: the redrawn row would look like a delete that
    // did not happen, as with presets and filters.
    reportError(error, {
      channel: 'action',
      fallback: 'Failed to delete the group.',
    });
    return;
  }
  markChangesSaved();
  // The owner may have moved to another view while the delete ran; the list
  // is then read when that view next opens, and is not forced back here.
  if (token !== framesViewToken) return;
  await loadGroups(groupPage);
  document.getElementById('group-new').focus();
}

/** Closes the delete confirmation without deleting. */
function keepGroup() {
  const trigger = groupDeleteTrigger;
  hideGroupDeleteConfirm();
  trigger?.focus();
}

/** Fills the group form's Config field with every config. */
function fillGroupConfigOptions(configs, selectedId) {
  document.getElementById('group-config').replaceChildren(
    ...configs.map((config) => {
      const option = document.createElement('option');
      option.value = config.id;
      const name = config.attributes?.name || config.id;
      option.textContent = config.attributes?.is_active
        ? `${name} (default)`
        : name;
      return option;
    }),
  );
  document.getElementById('group-config').value = selectedId;
}

/** Fills the group form from a frame_groups resource. */
function applyGroupDetail(resource, configs) {
  groupEdit = resource;
  const name = resource.attributes?.name || '';
  document.getElementById('group-detail-title').textContent = name;
  document.getElementById('group-name').value = name;
  fillGroupConfigOptions(configs, resource.relationships?.config?.data?.id);
  const count = resource.relationships?.frames?.data?.length || 0;
  document.getElementById('group-frames-note').textContent =
    `${count} ${count === 1 ? 'frame is' : 'frames are'} in this group. ` +
    'A frame joins or leaves a group on its own Edit screen, in its Group field.';
}

/**
 * Opens the group form: a new group for null, else the group with that id.
 *
 * @param {string|null} groupId
 */
export async function openGroupEdit(groupId = null) {
  const view = document.getElementById('group-detail-view');
  const form = document.getElementById('group-detail-form');
  clearViewPlaceholder(view);
  const saveBtn = bindDetailActions(
    'frames-detail-save',
    'frames-detail-back',
    saveGroup,
    () => loadGroups(groupPage),
  );
  showFramesView('group-edit');
  const token = framesViewToken;
  groupEdit = null;
  form.style.display = '';

  let resource = null;
  let configs;
  try {
    [resource, configs] = await Promise.all([
      groupId === null
        ? null
        : fetchJsonApi(
            buildApiUrl(`frame_groups/${encodeURIComponent(groupId)}`),
          ).then(unwrapResource),
      readConfigs(),
    ]);
    if (groupId !== null && !resource) throw new Error('Group not found');
  } catch (error) {
    if (token !== framesViewToken) return;
    document.getElementById('group-detail-title').textContent = '';
    form.style.display = 'none';
    // Nothing to save without the group or the configs; Back still works.
    saveBtn.disabled = true;
    reportError(error, {
      channel: 'view',
      fallback: 'Failed to load the group.',
      target: view,
    });
    return;
  }
  if (token !== framesViewToken) return;
  groupFormConfigs = configs;
  if (resource) {
    applyGroupDetail(resource, configs);
    return;
  }
  document.getElementById('group-detail-title').textContent = 'New Group';
  document.getElementById('group-name').value = '';
  const defaultConfig = configs.find((c) => c.attributes?.is_active);
  fillGroupConfigOptions(configs, (defaultConfig || configs[0])?.id);
  document.getElementById('group-frames-note').textContent =
    'A frame joins a group on its own Edit screen, in its Group field.';
}

/** Saves the group form: POST for a new group, a complete PUT otherwise. */
async function saveGroup(saveBtn) {
  const creating = groupEdit === null;
  const configId = document.getElementById('group-config').value;
  let resource;
  try {
    resource = unwrapResource(
      await fetchJsonApi(
        buildApiUrl(creating ? 'frame_groups' : `frame_groups/${groupEdit.id}`),
        {
          method: creating ? 'POST' : 'PUT',
          body: JSON.stringify(
            buildResourceDocument(
              'frame_groups',
              creating ? null : groupEdit.id,
              { name: document.getElementById('group-name').value.trim() },
              { config: { data: { type: 'configs', id: configId } } },
            ),
          ),
        },
      ),
    );
  } catch (error) {
    reportError(error, {
      channel: 'form',
      fallback: 'Failed to save the group.',
      disable: saveBtn,
    });
    return;
  }
  markChangesSaved();
  if (resource) applyGroupDetail(resource, groupFormConfigs);
  saveBtn.textContent = 'Saved!';
  setTimeout(() => {
    saveBtn.textContent = 'Save';
  }, 1500);
}

/**
 * Returns the focusable elements inside a container, in DOM order.
 *
 * Used to build the Tab-cycling focus trap for the settings modal. Scoped to
 * a conservative, commonly-focusable selector set rather than every possible
 * focusable element, which is sufficient for the modal's actual content
 * (buttons, inputs, selects, links, and the close control).
 *
 * Two hiding mechanisms have to be honoured, and neither can be read from a
 * computed style: jsdom does not resolve stylesheet rules, and
 * `offsetParent` requires a layout engine.
 *
 * - Inactive tab panels are hidden by the `.tab-content { display: none }`
 *   class rule in base.css, so their controls are excluded by panel
 *   membership: an element inside a `.tab-content` that lacks `.active` is
 *   not reachable.
 * - The plugin detail view, its action bar, and the main action bar are
 *   toggled with inline `style.display`, so those are excluded by walking
 *   ancestors for an inline `display: none` or a `hidden` attribute.
 *
 * @param {Element} container
 * @returns {Element[]}
 */
export function getFocusableElements(container) {
  const selector = [
    'a[href]',
    'button:not([disabled])',
    'input:not([disabled])',
    'select:not([disabled])',
    'textarea:not([disabled])',
    '[tabindex]:not([tabindex="-1"])',
  ].join(',');

  const isInInactiveTabPanel = (el) => {
    const panel = el.closest('.tab-content');
    return panel !== null && !panel.classList.contains('active');
  };

  const isVisible = (el) => {
    let node = el;
    while (node && node !== container.parentElement) {
      if (node.style && node.style.display === 'none') {
        return false;
      }
      if (node.hasAttribute && node.hasAttribute('hidden')) {
        return false;
      }
      node = node.parentElement;
    }
    return true;
  };

  return Array.from(container.querySelectorAll(selector)).filter(
    (el) => !isInInactiveTabPanel(el) && isVisible(el),
  );
}

/**
 * Opens or closes the tab list that the small-screen menu button shows.
 * Where the button is hidden, the list is always shown and this only keeps
 * aria-expanded honest.
 *
 * @param {boolean} open
 */
function setTabMenuOpen(open) {
  document
    .getElementById('tab-menu-btn')
    ?.setAttribute('aria-expanded', String(open));
}

/**
 * Marks the active tab for assistive technology and writes its name on the
 * small-screen menu button.
 */
function syncTabMenu() {
  const active = document.querySelector('.tab-btn.active');
  document.querySelectorAll('.tab-btn').forEach((btn) => {
    if (btn === active) {
      btn.setAttribute('aria-current', 'true');
    } else {
      btn.removeAttribute('aria-current');
    }
  });
  const menuBtn = document.getElementById('tab-menu-btn');
  if (active && menuBtn) menuBtn.textContent = active.textContent;
}

function initSettingsModal() {
  const modal = document.getElementById('settings-modal');
  const logoIcon = document.getElementById('logo-icon');
  const closeBtn = document.getElementById('close-modal');
  const cancelBtn = document.getElementById('cancel-settings');
  const saveBtn = document.getElementById('save-settings');
  const tabBtns = document.querySelectorAll('.tab-btn');

  settingsAccess = initSettingsAccess({
    modal,
    buildApiUrl,
    // After a login the window opens again as on a fresh tap, on Display.
    onSignedIn: async () => {
      document.querySelector('.tab-btn[data-tab="display"]').click();
      logoIcon.click();
    },
    onSessionChange: () => liveSettings?.sessionChanged(),
  });

  logoIcon.addEventListener('click', async () => {
    modal.classList.add('open');
    modal.dataset.changesSaved = 'false';
    pickedConfigId = null;
    showConfigPickerFor(document.querySelector('.tab-btn.active')?.dataset.tab);
    setTabMenuOpen(false);
    liveSettings?.windowOpened();
    cancelBtn.textContent = 'Cancel';
    cancelBtn.classList.remove('btn-primary');
    cancelBtn.classList.add('btn-secondary');

    // Focus moves into the panel on open, immediately rather than after the
    // config load below settles. The close button is always present and
    // visible regardless of which tab or load state is active, so it is a
    // safe first-focus target.
    closeBtn.focus();

    // No admin call is made before a login exists. Without one, the probe
    // shows the login or setup screen and the form opens the settings.
    if (
      !settingsAccess.hasSession() &&
      !(await settingsAccess.ensureSignedIn())
    ) {
      return;
    }

    // Reset plugin detail view
    document.getElementById('plugin-detail-view').style.display = 'none';
    document.getElementById('plugin-list-view').style.display = '';
    document.getElementById('main-actions').style.display = '';
    showFilterView('list');
    // The open tab is kept from last time, so a Groups tab opens on its list.
    const openFramesView = () =>
      showFramesView(
        document.querySelector('.tab-btn.active')?.dataset.tab === 'groups'
          ? 'groups'
          : 'frames',
      );
    openFramesView();

    const activeTab = document.querySelector('.tab-content.active');
    const sections = activeTab.querySelectorAll('.settings-section');
    sections.forEach((s) => (s.style.display = 'none'));
    const spinner = document.createElement('div');
    spinner.className = 'spinner';
    activeTab.appendChild(spinner);
    // Reset per-open theme-control state so a stale value from a previous
    // open cannot leak into this one; the stored theme and the themes
    // collection are fetched in parallel and may settle in either order.
    _pendingStoredTheme = null;
    _themeOptionsLoaded = false;
    _themesFetchFailed = false;
    await Promise.all([loadConfig(), loadThemeOptions(), loadConfigPicker()]);
    spinner.remove();
    sections.forEach((s) => (s.style.display = ''));

    // Ensure plugin detail stays hidden after section restore
    document.getElementById('plugin-detail-view').style.display = 'none';
    document.getElementById('plugin-detail-actions').style.display = 'none';
    // The section restore above also revealed every Filters and Frames view.
    showFilterView('list');
    openFramesView();
    // The Account tab has its own reads, made when the tab opens.
    if (activeTab.id === 'tab-account') await settingsAccess.loadAccount();
  });

  const closeModal = () => {
    const changesSaved = modal.dataset.changesSaved === 'true';
    if (changesSaved) {
      location.reload();
    } else {
      modal.classList.remove('open');
      liveSettings?.windowClosed();
      settingsAccess.windowClosed();
      // Focus returns to the control that opened the modal.
      logoIcon.focus();
    }
  };
  closeSettingsWindow = closeModal;

  closeBtn.addEventListener('click', closeModal);
  cancelBtn.addEventListener('click', closeModal);

  modal.addEventListener('click', (e) => {
    if (e.target === modal) {
      closeModal();
    }
  });

  document.addEventListener('keydown', (e) => {
    if (!modal.classList.contains('open')) {
      return;
    }

    if (e.key === 'Escape') {
      closeModal();
      return;
    }

    // Focus trap: Tab and Shift+Tab cycle within the modal's focusable
    // elements instead of escaping to the rest of the page.
    if (e.key === 'Tab') {
      const focusable = getFocusableElements(modal);
      if (focusable.length === 0) {
        return;
      }
      const first = focusable[0];
      const last = focusable[focusable.length - 1];

      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }
  });

  tabBtns.forEach((btn) => {
    btn.addEventListener('click', async () => {
      const tabName = btn.dataset.tab;
      if (tabName !== 'account') settingsAccess.viewChanged();

      const leftTab = document.querySelector('.tab-btn.active')?.dataset.tab;
      tabBtns.forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      syncTabMenu();
      // Picking a row closes the small-screen list. That row is hidden now,
      // so focus moves to the menu button rather than being lost.
      const menuBtn = document.getElementById('tab-menu-btn');
      if (menuBtn?.getAttribute('aria-expanded') === 'true') {
        setTabMenuOpen(false);
        menuBtn.focus();
      }
      showConfigPickerFor(tabName);
      // Presets can rename, delete or add configs, so the picker reads the
      // list again before it shows.
      if (
        leftTab === 'presets' &&
        !CONFIG_PICKER_HIDDEN_TABS.includes(tabName)
      ) {
        loadConfigPicker();
      }

      document.querySelectorAll('.tab-content').forEach((content) => {
        content.classList.remove('active');
      });
      document.getElementById(`tab-${tabName}`).classList.add('active');

      // Always restore main action buttons and hide plugin detail when switching tabs
      document.getElementById('main-actions').style.display = '';
      document.getElementById('plugin-detail-actions').style.display = 'none';
      document.getElementById('plugin-detail-view').style.display = 'none';
      showFilterView('list');
      showFramesView('frames');

      if (tabName === 'frames') {
        const framesTab = document.getElementById('tab-frames');
        document.getElementById('frame-list-view').style.display = 'none';
        const spinner = document.createElement('div');
        spinner.className = 'spinner';
        framesTab.appendChild(spinner);
        await loadFrames();
        spinner.remove();
      }

      if (tabName === 'groups') {
        const groupsTab = document.getElementById('tab-groups');
        document.getElementById('group-list-view').style.display = 'none';
        const spinner = document.createElement('div');
        spinner.className = 'spinner';
        groupsTab.appendChild(spinner);
        await loadGroups();
        spinner.remove();
      }

      if (tabName === 'filters') {
        const filtersTab = document.getElementById('tab-filters');
        document.getElementById('filter-list-view').style.display = 'none';
        const spinner = document.createElement('div');
        spinner.className = 'spinner';
        filtersTab.appendChild(spinner);
        // The list marks the picked config's filter, so it waits for it.
        await loadFilterSettings();
        await loadFilters();
        spinner.remove();
      }

      if (tabName === 'tasks') {
        const taskTab = document.getElementById('tab-tasks');
        const sections = taskTab.querySelectorAll(
          '.settings-section, .task-pagination',
        );
        sections.forEach((s) => (s.style.display = 'none'));
        const spinner = document.createElement('div');
        spinner.className = 'spinner';
        taskTab.appendChild(spinner);
        await loadTasks();
        spinner.remove();
        sections.forEach((s) => (s.style.display = ''));
      }

      if (tabName === 'presets') {
        const presetsTab = document.getElementById('tab-presets');
        const sections = presetsTab.querySelectorAll(
          '.settings-section, .preset-pagination',
        );
        sections.forEach((s) => (s.style.display = 'none'));
        const spinner = document.createElement('div');
        spinner.className = 'spinner';
        presetsTab.appendChild(spinner);
        await loadPresets();
        spinner.remove();
        sections.forEach((s) => (s.style.display = ''));
      }

      if (tabName === 'account') {
        await settingsAccess.loadAccount();
      }

      if (tabName === 'plugins') {
        const pluginsTab = document.getElementById('tab-plugins');
        const listView = document.getElementById('plugin-list-view');
        listView.style.display = 'none';
        document.getElementById('plugin-detail-view').style.display = 'none';
        const spinner = document.createElement('div');
        spinner.className = 'spinner';
        pluginsTab.appendChild(spinner);
        await loadPlugins();
        spinner.remove();
      }
    });
  });

  saveBtn.addEventListener('click', async () => {
    await saveConfig();
  });

  const picker = document.getElementById('setting-config-picker');
  picker.addEventListener('change', () => pickConfig(picker.value));
  document.querySelectorAll('.edit-default-config').forEach((link) =>
    link.addEventListener('click', (event) => {
      event.preventDefault();
      editDefaultConfig();
    }),
  );

  // Task pagination buttons
  document
    .getElementById('task-page-prev')
    .addEventListener('click', () => loadTasks(taskPage - 1));
  document
    .getElementById('task-page-next')
    .addEventListener('click', () => loadTasks(taskPage + 1));

  // Preset pagination buttons
  document
    .getElementById('preset-page-prev')
    .addEventListener('click', () => loadPresets(presetPage - 1));
  document
    .getElementById('preset-page-next')
    .addEventListener('click', () => loadPresets(presetPage + 1));

  // Plugin pagination buttons
  document
    .getElementById('plugin-page-prev')
    .addEventListener('click', () => loadPlugins(pluginPage - 1));
  document
    .getElementById('plugin-page-next')
    .addEventListener('click', () => loadPlugins(pluginPage + 1));

  // The small-screen menu button opens and closes the tab list.
  const tabMenuBtn = document.getElementById('tab-menu-btn');
  tabMenuBtn?.addEventListener('click', () =>
    setTabMenuOpen(tabMenuBtn.getAttribute('aria-expanded') !== 'true'),
  );

  // Frames and Groups tab controls. The Frames and Groups buttons are kept
  // for themes that show them; they open the tab with the same name.
  document
    .getElementById('frames-view-frames')
    .addEventListener('click', () =>
      document.querySelector('.tab-btn[data-tab="frames"]').click(),
    );
  document
    .getElementById('frames-view-groups')
    .addEventListener('click', () =>
      document.querySelector('.tab-btn[data-tab="groups"]').click(),
    );
  document
    .getElementById('frame-page-prev')
    .addEventListener('click', () => loadFrames(framePage - 1));
  document
    .getElementById('frame-page-next')
    .addEventListener('click', () => loadFrames(framePage + 1));
  document
    .getElementById('group-page-prev')
    .addEventListener('click', () => loadGroups(groupPage - 1));
  document
    .getElementById('group-page-next')
    .addEventListener('click', () => loadGroups(groupPage + 1));
  document
    .getElementById('group-new')
    .addEventListener('click', () => openGroupEdit(null));
  document
    .getElementById('group-delete-confirm-yes')
    .addEventListener('click', deleteGroup);
  document
    .getElementById('group-delete-confirm-no')
    .addEventListener('click', keepGroup);
  document
    .getElementById('frame-device-type')
    .addEventListener('change', (e) => applyFrameFlagDefaults(e.target.value));

  // Filters tab controls
  document
    .getElementById('filter-enabled-toggle')
    .addEventListener('change', (e) => saveFilteringSwitch(e.target));
  document
    .getElementById('filter-new')
    .addEventListener('click', () => openFilterDetail(null));
  document
    .getElementById('filter-rule-add')
    .addEventListener('click', () => openRuleEditor(null));
  document
    .getElementById('filter-page-prev')
    .addEventListener('click', () => loadFilters(filterPage - 1));
  document
    .getElementById('filter-page-next')
    .addEventListener('click', () => loadFilters(filterPage + 1));
  document
    .getElementById('filter-rule-page-prev')
    .addEventListener('click', () => loadFilterRules(filterRulePage - 1));
  document
    .getElementById('filter-rule-page-next')
    .addEventListener('click', () => loadFilterRules(filterRulePage + 1));
  document
    .getElementById('filter-tag-page-prev')
    .addEventListener('click', () => loadTagPage(filterTagPage - 1));
  document
    .getElementById('filter-tag-page-next')
    .addEventListener('click', () => loadTagPage(filterTagPage + 1));

  // Library maintenance buttons
  document.getElementById('task-reset-count').addEventListener('click', () => {
    startTask('reset_image_count');
  });
  document.getElementById('task-clear-cache').addEventListener('click', () => {
    startTask('clear_cache');
  });
  document
    .getElementById('task-rescan-library')
    .addEventListener('click', () => {
      startTask('rescan_library');
    });
}
