/**
 * Builds the X-Smplfrm-Display header the frame sends on its image requests.
 *
 * The server logs it once per display each time it changes (logger
 * `smplfrm.middleware.display_status`), and keeps the latest value of each
 * field on this frame's status, so an owner can see why a screen went to
 * sleep. iPad Safari sends a Mac User-Agent, so the page says what it is
 * doing itself.
 *
 * Theme-neutral: nothing here reads or names the active theme.
 */
import { GESTURE_EVENTS, keepAwakeStatus } from './keepAwake.js';

export const DISPLAY_STATUS_HEADER = 'X-Smplfrm-Display';

const DISPLAY_MODES = ['fullscreen', 'standalone', 'minimal-ui', 'browser'];

// The server accepts up to seven digits.
const MAX_COUNT = 9999999;

// Sent only by a frame with keep-awake on; the server drops them otherwise.
export const KEEP_AWAKE_FIELDS = Object.freeze([
  'wake_lock_api',
  'lock',
  'video',
  'video_time',
  'video_muted',
  'video_loop',
  'video_visible',
  'video_pip',
]);

let lastGestureAt = null;
let sendKeepAwake = true;

const noteGesture = () => {
  lastGestureAt = Date.now();
};

/**
 * Starts counting the time since the last tap or key press.
 *
 * @param {{keepAwake?: boolean}} [options] keepAwake false leaves the
 *   keep-awake fields out of the header.
 * @returns {() => void} Removes the listeners.
 */
export function initDisplayStatus({ keepAwake = true } = {}) {
  sendKeepAwake = keepAwake;
  GESTURE_EVENTS.forEach((type) =>
    document.addEventListener(type, noteGesture, {
      capture: true,
      passive: true,
    }),
  );
  return () => {
    GESTURE_EVENTS.forEach((type) =>
      document.removeEventListener(type, noteGesture, { capture: true }),
    );
    lastGestureAt = null;
    sendKeepAwake = true;
  };
}

const flag = (value) => (value ? '1' : '0');
// `none` when there is no fallback video to describe.
const videoFlag = (value) =>
  value === null || value === undefined ? 'none' : flag(value);

function displayMode() {
  const mode = DISPLAY_MODES.find(
    (name) => window.matchMedia?.(`(display-mode: ${name})`)?.matches,
  );
  if (mode && mode !== 'browser') {
    return mode;
  }
  // iOS home-screen pages set navigator.standalone.
  return navigator.standalone === true ? 'standalone' : 'browser';
}

const count = (value) =>
  value === null || value === undefined
    ? 'none'
    : String(Math.min(Math.max(0, Math.floor(value)), MAX_COUNT));

/**
 * The status as `key=value` pairs joined by `;`, in a fixed order. Values
 * are fixed words, `0`/`1`, or whole numbers, so the header stays ASCII and
 * under 300 characters. The server drops anything else. Reading it changes
 * nothing, so two calls in a row give the same string.
 *
 * @returns {string}
 */
export function buildDisplayStatus() {
  const awake = keepAwakeStatus();
  const fields = [
    ['secure_context', flag(window.isSecureContext)],
    ['wake_lock_api', flag(navigator.wakeLock)],
    ['lock', awake.lock],
    ['video', awake.video],
    ['video_time', awake.videoProgress ?? 'none'],
    ['video_muted', videoFlag(awake.videoMuted)],
    ['video_loop', awake.videoLoop ?? 'none'],
    ['video_visible', videoFlag(awake.videoVisible)],
    ['video_pip', count(awake.videoPipExits)],
    [
      'fullscreen',
      flag(document.fullscreenElement || document.webkitFullscreenElement),
    ],
    ['standalone', displayMode()],
    ['visibility', document.visibilityState],
    [
      'gesture_age',
      count(
        lastGestureAt === null ? null : (Date.now() - lastGestureAt) / 1000,
      ),
    ],
  ];
  return fields
    .filter(([key]) => sendKeepAwake || !KEEP_AWAKE_FIELDS.includes(key))
    .map(([key, value]) => `${key}=${value}`)
    .join(';');
}

/**
 * Headers to add to a request to `url`: the status header when `url` is on
 * the page's own origin, and nothing otherwise.
 *
 * A custom header makes a cross-origin request send a CORS preflight, which
 * smplFrm does not answer, so it would break the request when SMPL_FRM_HOST
 * names another address than the one the page was opened at.
 *
 * @param {string} url
 * @returns {Record<string, string>}
 */
export function displayStatusHeaders(url) {
  try {
    if (new URL(url, window.location.href).origin !== window.location.origin) {
      return {};
    }
  } catch {
    return {};
  }
  return { [DISPLAY_STATUS_HEADER]: buildDisplayStatus() };
}
