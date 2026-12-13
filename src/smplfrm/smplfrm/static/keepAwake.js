/**
 * Keeps the frame's screen on, and wires the fullscreen button.
 *
 * Theme-neutral: nothing here reads or names the active theme.
 */
import { reportError } from './uiErrors.js';

// Self-hosted, about 3 KB: two seconds of 64x64 black H.264 plus a silent
// mono AAC track, resolved next to this module so it follows STATIC_URL.
// The audio track is there for Safari, which keeps the screen on only for
// media with audio (see createFallbackVideo). Made with:
//   ffmpeg -f lavfi -i color=c=black:s=64x64:r=10:d=2 \
//     -f lavfi -i anullsrc=r=22050:cl=mono -t 2 \
//     -c:v libx264 -profile:v baseline -level 3.0 -pix_fmt yuv420p \
//     -tune stillimage -c:a aac -b:a 16k -shortest \
//     -movflags +faststart -map_metadata -1 keep-awake.mp4
const KEEP_AWAKE_VIDEO_PATH = './assets/keep-awake.mp4';

// The video jumps back to the start once it passes this many seconds, so
// it never reaches its end. Half of the 2 s clip leaves room for
// `timeupdate`, which fires about every 250 ms.
const RESTART_AFTER_SECONDS = 1;

// `timeupdate` fires at least every 250 ms while a video plays (HTML spec),
// so no progress for 2 s means it is not really moving.
const PROGRESS_WINDOW_MS = 2000;

const IDLE_STATUS = Object.freeze({
  lock: 'none',
  video: 'none',
  videoProgress: null,
  videoMuted: null,
  videoLoop: null,
  videoVisible: null,
  videoPipExits: null,
});

// The running initKeepAwake(): { status, wakeFromGesture }, or null.
// shortcut: one keep-awake instance at a time; the frame starts one. Make
// this a map keyed by instance if per-client toggles (#326) need more.
let active = null;

// The events that give user activation in the HTML spec. A finger tap
// fires pointerdown, pointerup, touchend, click; activation starts at
// pointerup, so pointerdown is not one of them. Shared with
// displayStatus.js for gesture_age.
export const GESTURE_EVENTS = ['pointerup', 'touchend', 'click', 'keydown'];

/**
 * An error's name, letters only, so it can go in a header and a log line.
 *
 * @param {unknown} error
 * @returns {string}
 */
function errorName(error) {
  const name = String(error?.name ?? '').replace(/[^A-Za-z]/g, '');
  return name.slice(0, 40) || 'Error';
}

/**
 * What keep-awake is doing now, for the display status header.
 *
 * `lock` is `held`, `refused:<ErrorName>` or `none`. `video` is `none` (no
 * fallback video), `playing`, `paused`, `blocked:<ErrorName>` (play() was
 * refused) or `error:<MediaError code>` (`0` when the error event carries
 * no MediaError). `videoProgress` is `advancing` when the video's time
 * moved in the last 2 s, `stalled` when not. `videoMuted` is true or false,
 * `videoLoop` is `attr` (the loop attribute is set) or `manual`,
 * `videoVisible` says whether the video is rendered and on screen (see
 * isVideoVisible), and `videoPipExits` counts the times Picture in Picture
 * was undone. All five are null without a video.
 *
 * @returns {{lock: string, video: string, videoProgress: string|null,
 *   videoMuted: boolean|null, videoLoop: string|null,
 *   videoVisible: boolean|null, videoPipExits: number|null}}
 */
export function keepAwakeStatus() {
  return active ? active.status() : { ...IDLE_STATUS };
}

/**
 * Starts the keep-awake video with sound, now, if nothing keeps the screen
 * on yet (no wake lock, and no video playing with sound). Does nothing
 * while a wake lock is held.
 *
 * Call it at the top of a tap or click handler, before anything that uses
 * up the tap's user activation, such as requestFullscreen() in Chrome;
 * play() does not use it up.
 *
 * Why the fullscreen button calls it although the document listens for
 * gestures too: within one `click`, the button's handler runs before the
 * document's listener, and requestFullscreen() would use up the activation
 * first. On a finger tap or a key press the document's earlier `pointerup`
 * or `keydown` has usually started the sound already, and this returns at
 * once. It matters for a click that arrives alone, such as one from an
 * assistive tool.
 */
export function keepAwakeFromGesture() {
  active?.wakeFromGesture();
}

/**
 * True when the video is rendered, has `visibility: visible`, and is big
 * and on screen enough for Chrome (see createFallbackVideo). WebKit checks
 * the renderer, `visibility` and whether it meets the viewport; it does not
 * look at opacity. See isVisibleInDocumentRect in
 * https://github.com/WebKit/WebKit/blob/main/Source/WebCore/rendering/RenderElement.cpp
 *
 * @param {HTMLVideoElement} video
 * @returns {boolean}
 */
function isVideoVisible(video) {
  if (!video.isConnected) {
    return false;
  }
  const style = window.getComputedStyle(video);
  if (style.display === 'none' || style.visibility !== 'visible') {
    return false;
  }
  const rect = video.getBoundingClientRect();
  const area = rect.width * rect.height;
  const viewWidth = window.innerWidth;
  const viewHeight = window.innerHeight;
  if (!area || !viewWidth || !viewHeight) {
    return false;
  }
  const shownWidth = Math.min(rect.right, viewWidth) - Math.max(rect.left, 0);
  const shownHeight = Math.min(rect.bottom, viewHeight) - Math.max(rect.top, 0);
  const shown = Math.max(0, shownWidth) * Math.max(0, shownHeight);
  return shown / area >= 0.75 && shown / (viewWidth * viewHeight) >= 0.2;
}

/**
 * Builds the fallback video: unmuted, inline, invisible, and never looping.
 *
 * Safari keeps the screen on only for media that plays, has audio it could
 * produce, is not muted, and does not loop. WebKit's
 * HTMLMediaElement::shouldDisableSleep() returns no sleep block when
 * `loop()` is set or the `ended` event was sent, and counts a muted video
 * as video only. See
 * https://github.com/WebKit/WebKit/blob/main/Source/WebCore/html/HTMLMediaElement.cpp
 * So the clip carries a silent audio track, is never muted once a tap
 * allows sound, and is sent back to the start by hand before it ends.
 *
 * Chrome only keeps the screen on for a playing video that is at least 75%
 * on screen and covers at least 20% of the window, so a 1px or off-screen
 * video would not work. It is stretched over the whole window instead, with
 * opacity 0 and no pointer events, behind every other element. See
 * https://chromium.googlesource.com/chromium/src/+/main/third_party/blink/renderer/core/html/media/video_wake_lock.cc
 *
 * Picture in Picture and AirPlay are turned off. `disablePictureInPicture`
 * reflects the attribute (HTMLVideoElement+PictureInPicture.idl), and
 * `x-webkit-airplay="deny"` is read by
 * HTMLMediaElement::isWirelessPlaybackTargetDisabledChanged(). Neither is
 * read when iPadOS starts Picture in Picture by itself as Safari goes to
 * the background, so initKeepAwake() also pauses the video then.
 *
 * `prefers-reduced-motion` is not consulted: the video shows nothing.
 *
 * @returns {HTMLVideoElement}
 */
function createFallbackVideo() {
  const video = document.createElement('video');
  video.muted = false;
  video.loop = false;
  video.playsInline = true;
  video.disablePictureInPicture = true;
  // iOS reads the attribute, not only the property, for inline playback.
  video.setAttribute('playsinline', '');
  video.setAttribute('aria-hidden', 'true');
  video.setAttribute('disablepictureinpicture', '');
  video.setAttribute('disableremoteplayback', '');
  video.setAttribute('x-webkit-airplay', 'deny');
  video.tabIndex = -1;
  Object.assign(video.style, {
    position: 'fixed',
    top: '0',
    left: '0',
    width: '100%',
    height: '100%',
    opacity: '0',
    pointerEvents: 'none',
    zIndex: '-1',
  });
  const restart = () => {
    video.currentTime = 0;
  };
  video.addEventListener('timeupdate', () => {
    if (video.currentTime > RESTART_AFTER_SECONDS) {
      restart();
    }
  });
  // A backstop: if the clip does end, start it again.
  video.addEventListener('ended', () => {
    restart();
    video.play().catch(() => {});
  });
  // Resolved here, not at import, so importing this module never fails.
  video.src = new URL(KEEP_AWAKE_VIDEO_PATH, import.meta.url).href;
  return video;
}

/**
 * Keeps the screen from dimming while the frame is shown.
 *
 * Asks for a screen wake lock now, whenever the page becomes visible again
 * (the browser drops the lock when the tab is hidden), when the browser
 * drops it while the page stays visible, and on a tap or key press while
 * neither the lock nor a video with sound is running. The Wake Lock API
 * needs a secure context (HTTPS or localhost), so on a plain-http LAN
 * address, or a browser without it, a hidden video is played instead. If
 * the lock is granted later, the video is paused. The video is also paused
 * while the page is hidden, so iPadOS has nothing to move into Picture in
 * Picture.
 *
 * Returns a function that removes the listeners, releases the lock and
 * removes the video. It also covers a request still in flight: a lock
 * granted after stop() is released, and no video is created.
 */
export function initKeepAwake() {
  let sentinel = null;
  let video = null;
  let lockRequest = null;
  let stopped = false;
  let lockError = null;
  let playError = null;
  let mediaErrorCode = null;
  let lastSampleTime = null;
  let lastProgressAt = null;
  let pipExits = 0;

  const holdsLock = () => Boolean(sentinel && !sentinel.released);
  const pageVisible = () => document.visibilityState === 'visible';
  // A muted video keeps Chrome awake but not Safari, so taps are still
  // listened for until one lets the video play with sound.
  const isAwake = () =>
    holdsLock() || Boolean(video && !video.paused && !video.muted);

  const videoState = () => {
    if (!video) {
      return 'none';
    }
    if (mediaErrorCode !== null) {
      return `error:${mediaErrorCode}`;
    }
    if (!video.paused) {
      return 'playing';
    }
    return playError ? `blocked:${playError}` : 'paused';
  };

  // Read from samples taken by `timeupdate`, so building a header twice in
  // a row gives the same answer.
  const videoProgress = () => {
    const moving =
      !video.paused &&
      lastProgressAt !== null &&
      Date.now() - lastProgressAt <= PROGRESS_WINDOW_MS;
    return moving ? 'advancing' : 'stalled';
  };

  const status = () => {
    let lock = 'none';
    if (holdsLock()) {
      lock = 'held';
    } else if (lockError) {
      lock = `refused:${lockError}`;
    }
    if (!video) {
      return { ...IDLE_STATUS, lock };
    }
    return {
      lock,
      video: videoState(),
      videoProgress: videoProgress(),
      videoMuted: video.muted,
      videoLoop: video.loop ? 'attr' : 'manual',
      videoVisible: isVideoVisible(video),
      videoPipExits: pipExits,
    };
  };

  const pauseVideo = () => {
    video?.pause();
  };

  // Undoes Picture in Picture if the system starts it anyway. Both APIs
  // are feature-detected and their failures ignored.
  const leavePictureInPicture = (target) => {
    pipExits += 1;
    target.pause();
    if (document.pictureInPictureElement) {
      document.exitPictureInPicture?.()?.catch?.(() => {});
    }
    try {
      if (target.webkitPresentationMode === 'picture-in-picture') {
        target.webkitSetPresentationMode?.('inline');
      }
    } catch {
      // Not allowed now; the video is paused, which is what matters.
    }
  };

  const requestLock = async () => {
    if (!navigator.wakeLock) {
      return false;
    }
    try {
      const lock = await navigator.wakeLock.request('screen');
      if (stopped) {
        lock.release();
        return false;
      }
      lock.addEventListener('release', () => {
        if (sentinel !== lock) {
          return;
        }
        sentinel = null;
        // Hiding the tab also releases the lock; visibilitychange covers
        // that. A release while visible (battery saver, system policy) is
        // asked for again here, so an untouched frame does not dim.
        if (!stopped && pageVisible()) {
          attempt();
        }
      });
      sentinel = lock;
      lockError = null;
      return true;
    } catch (error) {
      lockError = errorName(error);
      reportError(error, {
        channel: 'silent',
        fallback: 'Screen wake lock refused; using the video fallback',
      });
      return false;
    }
  };

  // One lock request at a time, so a tap during the load request does not
  // take a second lock. Only the lock waits here; a tap starts the video
  // without waiting, so no tap is lost.
  const requestLockOnce = () => {
    lockRequest ??= requestLock().finally(() => {
      lockRequest = null;
    });
    return lockRequest;
  };

  const ensureVideo = () => {
    if (video) {
      return;
    }
    const created = createFallbackVideo();
    // The element ignores a decode or network failure; it only reaches
    // the server log through the status header.
    created.addEventListener('error', () => {
      mediaErrorCode = created.error?.code ?? 0;
    });
    created.addEventListener('timeupdate', () => {
      if (created.currentTime !== lastSampleTime) {
        lastSampleTime = created.currentTime;
        lastProgressAt = Date.now();
      }
    });
    created.addEventListener('enterpictureinpicture', () =>
      leavePictureInPicture(created),
    );
    created.addEventListener('webkitpresentationmodechanged', () => {
      if (created.webkitPresentationMode === 'picture-in-picture') {
        leavePictureInPicture(created);
      }
    });
    video = created;
    document.body.appendChild(created);
  };

  // After play() settles: stop again if keep-awake was stopped or the page
  // was hidden meanwhile.
  const played = () => {
    playError = null;
    mediaErrorCode = null;
    if (stopped || !pageVisible()) {
      pauseVideo();
    }
  };

  // play() runs before this returns, so inside a tap handler it uses the
  // tap's user activation.
  const callPlay = (target) => {
    try {
      return Promise.resolve(target.play());
    } catch (error) {
      return Promise.reject(error);
    }
  };

  const playVideo = () => {
    ensureVideo();
    const target = video;
    if (!target.paused && !target.muted) {
      return Promise.resolve();
    }
    // With sound first: only then does Safari keep the screen on. The
    // track is silent. Browsers refuse this until the first tap.
    target.muted = false;
    return callPlay(target).then(played, async () => {
      if (stopped || video !== target || !pageVisible()) {
        return;
      }
      // Muted until the next tap: enough for Chrome, not for Safari.
      target.muted = true;
      try {
        await target.play();
        played();
      } catch (error) {
        playError = errorName(error);
        // Usually "needs a user gesture"; the next tap or key press tries
        // again.
        reportError(error, {
          channel: 'silent',
          fallback: 'Keep-awake video blocked until the next tap',
        });
      }
    });
  };

  // Gesture listeners are only needed while nothing keeps the screen on.
  const listenForGestures = (on) => {
    GESTURE_EVENTS.forEach((type) =>
      on
        ? document.addEventListener(type, onGesture, { passive: true })
        : document.removeEventListener(type, onGesture),
    );
  };

  const updateListeners = () => {
    if (!stopped) {
      listenForGestures(!isAwake());
    }
  };

  const keepAwake = async () => {
    if (!pageVisible() || holdsLock()) {
      return;
    }
    if (await requestLockOnce()) {
      pauseVideo();
      return;
    }
    if (!stopped && pageVisible() && !holdsLock()) {
      await playVideo();
    }
  };

  function attempt() {
    return keepAwake().finally(updateListeners);
  }

  const wakeFromGesture = () => {
    if (stopped || holdsLock() || !pageVisible()) {
      return;
    }
    playVideo().finally(updateListeners);
  };

  // The video starts here, before any await, so it uses this tap's
  // activation; the lock request follows.
  function onGesture() {
    wakeFromGesture();
    attempt();
  }

  const onVisibilityChange = () => {
    if (pageVisible()) {
      attempt();
    } else {
      pauseVideo();
    }
  };

  const instance = { status, wakeFromGesture };
  active = instance;
  listenForGestures(true);
  document.addEventListener('visibilitychange', onVisibilityChange);
  window.addEventListener('pagehide', pauseVideo);
  attempt();

  return () => {
    stopped = true;
    if (active === instance) {
      active = null;
    }
    listenForGestures(false);
    document.removeEventListener('visibilitychange', onVisibilityChange);
    window.removeEventListener('pagehide', pauseVideo);
    sentinel?.release();
    sentinel = null;
    pauseVideo();
    video?.remove();
    video = null;
  };
}

/**
 * Shows #fullscreen-btn and makes it enter and leave fullscreen.
 *
 * The button stays hidden when the browser has no Fullscreen API
 * (`document.fullscreenEnabled` is false or missing, as on iPhone Safari).
 * shortcut: only the unprefixed API is used, so iPad Safari before 16.4
 * hides the button; add `webkitRequestFullscreen` if those are reported.
 *
 * A tap on the button also starts the keep-awake video with sound when
 * nothing keeps the screen on yet, so one tap does both.
 *
 * Returns a function that removes the listeners.
 */
export function initFullscreenButton() {
  const button = document.getElementById('fullscreen-btn');
  if (!button || !document.fullscreenEnabled) {
    return () => {};
  }
  const icon = button.querySelector('i');

  const sync = () => {
    const on = Boolean(document.fullscreenElement);
    button.setAttribute(
      'aria-label',
      on ? 'Exit fullscreen' : 'Enter fullscreen',
    );
    if (icon) {
      icon.className = on ? 'iconoir-collapse' : 'iconoir-expand';
    }
  };

  const toggle = async () => {
    // First, while this click's user activation is unused.
    keepAwakeFromGesture();
    try {
      if (document.fullscreenElement) {
        await document.exitFullscreen();
      } else {
        await document.documentElement.requestFullscreen();
      }
    } catch (error) {
      reportError(error, {
        channel: 'action',
        fallback: 'Fullscreen is not available here.',
      });
    }
  };

  button.addEventListener('click', toggle);
  document.addEventListener('fullscreenchange', sync);
  button.hidden = false;
  sync();

  return () => {
    button.removeEventListener('click', toggle);
    document.removeEventListener('fullscreenchange', sync);
  };
}
