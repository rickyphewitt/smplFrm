/**
 * What a failed answer means for the settings window's login.
 *
 * The fetch layer calls `noticeFailure` for every failed answer. The code in
 * the answer decides, never the status alone:
 *
 * - The login ended: 401 `authentication_required` or `setup_required`, or
 *   403 `forbidden` on an admin route. A 403 `csrf_failed` is a stale token
 *   and a 401 with another code is about something else, so neither counts.
 * - This browser is not approved as a frame: 401 `frame_not_paired` or
 *   `frame_blocked`. The login is fine.
 */

/** 401 codes that mean no login is live any more. */
export const SESSION_END_401_CODES = [
  'authentication_required',
  'setup_required',
];

/** 401 codes of a browser whose frame is not approved. */
export const FRAME_NOT_APPROVED_CODES = ['frame_not_paired', 'frame_blocked'];

/**
 * Routes of the signed-in user or of setup. They answer 403 `forbidden` for a
 * row that is already gone or a lost setup grant, which is not a lost login.
 * Every other route the window calls is an admin route or a display route, and
 * a display route never answers 403 `forbidden`.
 */
const ACCOUNT_ROUTES = [
  'login',
  'logout',
  'sessions',
  'users',
  'passwords',
  'setups',
];

let sessionEndedHandler = null;
let frameNotApprovedHandler = null;

export function onSessionEnded(handler) {
  sessionEndedHandler = handler;
}

export function onFrameNotApproved(handler) {
  frameNotApprovedHandler = handler;
}

/** Forgets both handlers. Used for testing. */
export function _resetSessionEndHandlers() {
  sessionEndedHandler = null;
  frameNotApprovedHandler = null;
}

/**
 * Says what a failed answer means.
 *
 * @param {number} status - HTTP status
 * @param {string|undefined} code - the `code` of the first error
 * @param {string} url - the request URL
 * @returns {'session-ended'|'frame-not-approved'|null}
 */
export function classifyFailure(status, code, url) {
  if (status === 401) {
    if (SESSION_END_401_CODES.includes(code)) return 'session-ended';
    if (FRAME_NOT_APPROVED_CODES.includes(code)) return 'frame-not-approved';
  }
  if (status === 403 && code === 'forbidden') {
    const route = /\/api\/v1\/([^/?#]+)/.exec(String(url))?.[1];
    return ACCOUNT_ROUTES.includes(route) ? null : 'session-ended';
  }
  return null;
}

/** Tells the registered handler about a failed answer, when it matters. */
export function noticeFailure(status, code, url) {
  const meaning = classifyFailure(status, code, url);
  if (meaning === 'session-ended') sessionEndedHandler?.();
  if (meaning === 'frame-not-approved') frameNotApprovedHandler?.();
}

/**
 * Reads the error code from a failed response the caller reads itself,
 * using a copy so the caller's body stays unread.
 */
export async function noticeFailedResponse(response, url) {
  let code;
  try {
    code = (await response.clone().json())?.errors?.[0]?.code;
  } catch {
    return; // A body that is not JSON carries no code.
  }
  noticeFailure(response.status, code, url);
}
