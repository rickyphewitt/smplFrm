import { noticeFailedResponse } from './sessionEnd.js';

// Module-level state
export let _rateLimited = false;
export const MAX_RETRIES = 3;
export const DEFAULT_RETRY_AFTER_SECONDS = 5;
export const TOAST_MIN_DISPLAY_MS = 10000;

// Timer ID for the toast auto-hide
let _toastHideTimer = null;

/**
 * Resets the rate-limited state. Used for testing.
 *
 * @param {boolean} value - The value to set _rateLimited to
 */
export function _setRateLimited(value) {
  _rateLimited = value;
}

/**
 * Shows the rate-limit informational toast.
 * Creates the toast element dynamically if it doesn't already exist in the DOM.
 * The toast stays visible for at least 10 seconds. If re-triggered during that
 * window, the timer resets to another 10 seconds.
 */
export function showRateLimitToast() {
  let toast = document.getElementById('rate-limit-toast');
  if (!toast) {
    toast = document.createElement('div');
    toast.id = 'rate-limit-toast';
    toast.className = 'rate-limit-toast';
    toast.style.opacity = '0';
    toast.style.pointerEvents = 'none';

    // Built from DOM nodes so every theme styles the glyph and link through
    // CSS: placement lives in base.css and colors in the active theme.
    const text = document.createElement('span');
    text.id = 'rate-limit-toast-text';
    const icon = document.createElement('i');
    icon.className = 'iconoir-hourglass';
    const link = document.createElement('a');
    link.href =
      'https://github.com/rickyphewitt/smplFrm/wiki/Environment-Variables#security';
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.textContent = 'Increase the rate limit';
    text.append(
      icon,
      document.createTextNode(' Requests are temporarily rate-limited. '),
      link,
    );
    toast.appendChild(text);
    document.body.appendChild(toast);
  }
  toast.classList.add('show');
  toast.style.opacity = '1';
  toast.style.pointerEvents = 'auto';

  // Reset the auto-hide timer on each 429 trigger
  if (_toastHideTimer !== null) {
    clearTimeout(_toastHideTimer);
    _toastHideTimer = null;
  }
}

/**
 * Schedules the toast to hide after the minimum display period.
 * Called when rate-limited state clears. If the toast was shown less than
 * 10 seconds ago, it waits the remaining time before hiding.
 */
export function hideRateLimitToast() {
  // Clear any existing hide timer
  if (_toastHideTimer !== null) {
    clearTimeout(_toastHideTimer);
  }
  // Schedule hide after minimum display period
  _toastHideTimer = setTimeout(() => {
    const toast = document.getElementById('rate-limit-toast');
    if (toast) {
      toast.classList.remove('show');
      toast.style.opacity = '0';
      toast.style.pointerEvents = 'none';
    }
    _toastHideTimer = null;
  }, TOAST_MIN_DISPLAY_MS);
}

/**
 * Wraps setTimeout in a Promise for async/await usage.
 *
 * @param {number} ms - Milliseconds to wait
 * @returns {Promise<void>}
 */
export function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * Extracts the wait duration from a 429 response's Retry-After header.
 *
 * @param {Response} response - The 429 response
 * @returns {number} - Seconds to wait (defaults to 5 if header is absent/invalid)
 */
export function parseRetryAfter(response) {
  const header = response.headers.get('Retry-After');
  if (header === null || header === undefined) {
    return DEFAULT_RETRY_AFTER_SECONDS;
  }
  const value = Number(header);
  if (Number.isFinite(value) && value > 0) {
    return value;
  }
  return DEFAULT_RETRY_AFTER_SECONDS;
}

/** Methods that change nothing, so they never carry the CSRF token. */
const SAFE_METHODS = ['GET', 'HEAD', 'OPTIONS'];

/**
 * Adds the CSRF token to a request that changes something. The server sets
 * the `smplfrm_csrf` cookie without `HttpOnly` so the page can copy it. It
 * is read on every call, because login gives it a new value.
 *
 * @param {RequestInit} init - Fetch options with plain-object headers
 */
function withCsrfHeader(init) {
  const method = (init.method || 'GET').toUpperCase();
  const cookie = document.cookie.match(/(?:^|;\s*)smplfrm_csrf=([^;]+)/);
  if (SAFE_METHODS.includes(method) || !cookie) {
    return init;
  }
  const headers = {
    ...init.headers,
    'X-CSRFToken': decodeURIComponent(cookie[1]),
  };
  return { ...init, headers };
}

/**
 * Wraps the browser fetch API with 429 retry/backoff logic.
 *
 * Adds the CSRF token to every request that changes something. Pass
 * `retry: false` for a call that must make one try (login, the setup calls,
 * the password change, the probe): a 429 comes back at once, with no wait, no retry and no
 * rate-limit toast, so the form can say how long to wait.
 *
 * @param {string} url - The request URL
 * @param {RequestInit & {retry?: boolean}} [options] - Standard fetch
 *   options, and `retry` (default true)
 * @returns {Promise<Response>} - The final response (success or exhausted 429)
 */
export async function resilientFetch(url, options = {}) {
  const { retry = true, ...rest } = options;
  const init = withCsrfHeader(rest);
  let response = await fetch(url, init);

  if (response.status === 429 && !retry) {
    return response;
  }

  if (response.status !== 429) {
    if (_rateLimited) {
      _rateLimited = false;
      hideRateLimitToast();
    }
    return response;
  }

  // First 429 — enter rate-limited state
  if (!_rateLimited) {
    _rateLimited = true;
    showRateLimitToast();
  }

  for (let attempt = 0; attempt < MAX_RETRIES; attempt++) {
    const waitSeconds = parseRetryAfter(response);
    console.debug(
      `[resilientFetch] 429 received (attempt ${attempt + 1}/${MAX_RETRIES}), retrying after ${waitSeconds}s`,
    );

    await sleep(waitSeconds * 1000);

    response = await fetch(url, init);

    if (response.status !== 429) {
      if (_rateLimited) {
        _rateLimited = false;
        hideRateLimitToast();
      }
      return response;
    }
  }

  // Exhausted retries — return the final 429 response
  console.debug(
    `[resilientFetch] 429 persisted after ${MAX_RETRIES} retries, returning 429 to caller`,
  );
  return response;
}

/**
 * Performs a single fetch for task-status polling without internal 429 retries.
 *
 * Unlike resilientFetch, this function does not build a retry chain on 429.
 * The task poll controller owns all scheduling decisions; returning the 429
 * response directly lets it apply the correct Retry-After backoff without
 * creating duplicate in-flight requests.
 *
 * The global rate-limit toast is still shown/hidden via the shared _rateLimited
 * flag so the general-purpose UI indicator remains accurate.
 *
 * @param {string} url - The task-status request URL
 * @param {RequestInit} [options] - Standard fetch options
 * @returns {Promise<Response>} - The response (any status, never retried)
 */
export async function taskPollFetch(url, options = {}) {
  const response = await fetch(url, options);

  if (response.status === 401 || response.status === 403) {
    await noticeFailedResponse(response, url);
  }

  if (response.status === 429) {
    if (!_rateLimited) {
      _rateLimited = true;
      showRateLimitToast();
    }
    return response;
  }

  if (_rateLimited) {
    _rateLimited = false;
    hideRateLimitToast();
  }
  return response;
}
