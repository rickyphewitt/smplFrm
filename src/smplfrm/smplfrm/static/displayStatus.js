/**
 * Builds the X-Smplfrm-Display header the frame sends on its image requests.
 *
 * The server logs it once per display each time it changes (logger
 * `smplfrm.middleware.display_status`), so an owner can see why a screen
 * went to sleep. iPad Safari sends a Mac User-Agent, so the page says what
 * it is doing itself. Log only: nothing reads this back.
 *
 * Theme-neutral: nothing here reads or names the active theme.
 */
import { keepAwakeStatus } from './keepAwake.js';

export const DISPLAY_STATUS_HEADER = 'X-Smplfrm-Display';

// The events that count as a user gesture; see GESTURE_EVENTS in
// keepAwake.js. pointerdown is left out: pointerup always follows it.
const GESTURE_EVENTS = ['pointerup', 'touchend', 'click', 'keydown'];

const DISPLAY_MODES = ['fullscreen', 'standalone', 'minimal-ui', 'browser'];

let lastGestureAt = null;
let lastVideoTime = null;

const noteGesture = () => {
  lastGestureAt = Date.now();
};

/**
 * Starts counting the time since the last tap or key press.
 *
 * @returns {() => void} Removes the listeners.
 */
export function initDisplayStatus() {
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

// `advancing` when currentTime moved since the last header. On the first
// header there is nothing to compare, so a time past zero counts as moving.
function videoTime(time) {
  if (time === null) {
    lastVideoTime = null;
    return 'none';
  }
  const moved = lastVideoTime === null ? time > 0 : time !== lastVideoTime;
  lastVideoTime = time;
  return moved ? 'advancing' : 'stalled';
}

/**
 * The status as `key=value` pairs joined by `;`, in a fixed order. Values
 * are fixed words, `0`/`1`, or whole seconds, so the header stays ASCII and
 * under 200 characters. The server drops anything else.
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
    ['video_time', videoTime(awake.videoTime)],
    ['video_muted', videoFlag(awake.videoMuted)],
    ['video_loop', awake.videoLoop ?? 'none'],
    ['video_visible', videoFlag(awake.videoVisible)],
    [
      'fullscreen',
      flag(document.fullscreenElement || document.webkitFullscreenElement),
    ],
    ['standalone', displayMode()],
    ['visibility', document.visibilityState],
    [
      'gesture_age',
      lastGestureAt === null
        ? 'none'
        : String(Math.floor((Date.now() - lastGestureAt) / 1000)),
    ],
  ];
  return fields.map(([key, value]) => `${key}=${value}`).join(';');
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
