/**
 * Live settings: a running frame learns that its settings changed and
 * reloads, without anyone touching it.
 *
 * The frame page bakes its config (theme, clock, timing, plugins) into the
 * HTML once. The server gives each frame a `settings_version`, a short
 * fingerprint of that baked-in state. The frame reads it once at load as its
 * baseline and again every SETTINGS_CHECK_MS. When it differs, a reload is
 * due, and the frame reloads at its next photo change, so no photo is cut
 * short.
 *
 * While the settings window is open the reload waits, so nobody loses an
 * edit. The window shows "Settings changed elsewhere" with a Reload now
 * button. Once the window closes, the reload happens at the next photo. A
 * window left with no pointer, key or touch input for
 * SETTINGS_IDLE_CLOSE_MS is closed for the user, and the reload follows at
 * the next photo. After a save from this window the notice is not shown:
 * closing the window reloads the page anyway.
 *
 * The notice shows only while the page holds a login. Over the login and
 * setup screens it stays hidden; after login it shows as usual.
 *
 * shortcut: the baseline is the first read after load, not a value in the
 * page. A save in the moment between the page render and that first read
 * gives a new baseline for an old page, so this frame misses that change
 * until the next one. If that shows up in practice, render the version into
 * the page and use it as the baseline.
 */

/** How often the frame reads its settings version. */
export const SETTINGS_CHECK_MS = 60000;

/** How long the settings window may sit with no input while a reload waits. */
export const SETTINGS_IDLE_CLOSE_MS = 10 * 60 * 1000;

/** Input that counts as someone using the settings window. */
const INPUT_EVENTS = ['pointerdown', 'pointermove', 'keydown', 'touchstart'];

/**
 * Starts the version check and returns the hooks main.js calls.
 *
 * @param {object} options
 * @param {() => Promise<string|null|undefined>} options.readVersion - the
 *   frame's current version; null when the frame no longer exists (the
 *   check stops), undefined when the read failed (tried again next time)
 * @param {HTMLElement} options.modal - the settings window
 * @param {() => void} options.closeWindow - closes the settings window
 * @param {() => void} [options.reload] - reloads the page
 * @param {() => boolean} [options.hasSession] - true while the page holds a
 *   login; the notice shows only then (default: always)
 * @returns {{ reloadAtPhotoChange: () => boolean, windowOpened: () => void,
 *   windowClosed: () => void, sessionChanged: () => void, stop: () => void }}
 */
export function startLiveSettings({
  readVersion,
  modal,
  closeWindow,
  reload = () => location.reload(),
  hasSession = () => true,
}) {
  const notice = document.getElementById('settings-changed-notice');
  const reloadNow = document.getElementById('settings-reload-now');

  let baseline;
  let reloadDue = false;
  let windowOpen = modal.classList.contains('open');
  let checkTimer = null;
  let idleTimer = null;
  let stopped = false;

  function savedFromThisWindow() {
    return modal.dataset.changesSaved === 'true';
  }

  function showNotice(show) {
    if (notice) notice.hidden = !(show && hasSession());
  }

  function stopIdleTimer() {
    clearTimeout(idleTimer);
    idleTimer = null;
  }

  function startIdleTimer() {
    stopIdleTimer();
    idleTimer = setTimeout(() => {
      idleTimer = null;
      if (windowOpen && reloadDue) closeWindow();
    }, SETTINGS_IDLE_CLOSE_MS);
  }

  function holdWhileOpen() {
    if (!savedFromThisWindow()) showNotice(true);
    startIdleTimer();
  }

  function onInput() {
    if (idleTimer !== null) startIdleTimer();
  }

  async function check() {
    checkTimer = null;
    const version = await readVersion();
    if (stopped) return;
    if (version === null) {
      stop();
      return;
    }
    if (typeof version === 'string') {
      if (baseline === undefined) {
        baseline = version;
      } else if (version !== baseline && !reloadDue) {
        reloadDue = true;
        if (windowOpen) holdWhileOpen();
      }
    }
    checkTimer = setTimeout(check, SETTINGS_CHECK_MS);
  }

  function stop() {
    stopped = true;
    clearTimeout(checkTimer);
    stopIdleTimer();
    INPUT_EVENTS.forEach((type) => modal.removeEventListener(type, onInput));
  }

  INPUT_EVENTS.forEach((type) =>
    modal.addEventListener(type, onInput, { passive: true }),
  );
  if (reloadNow) reloadNow.addEventListener('click', () => reload());
  showNotice(false);
  check();

  return {
    /**
     * Called just before the next photo shows. Reloads instead when a reload
     * is due and the settings window is closed.
     *
     * @returns {boolean} true when the page is reloading
     */
    reloadAtPhotoChange() {
      if (!reloadDue || windowOpen) return false;
      reload();
      return true;
    },
    windowOpened() {
      windowOpen = true;
      if (reloadDue) holdWhileOpen();
    },
    windowClosed() {
      windowOpen = false;
      showNotice(false);
      stopIdleTimer();
    },
    /**
     * Called when the page gains or loses its login. The notice follows: it
     * shows when a reload waits behind an open window, and hides otherwise.
     */
    sessionChanged() {
      showNotice(windowOpen && reloadDue && !savedFromThisWindow());
    },
    stop,
  };
}
