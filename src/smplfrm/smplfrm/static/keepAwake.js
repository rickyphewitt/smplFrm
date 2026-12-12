/**
 * Keeps the frame's screen on, and wires the fullscreen button.
 *
 * Theme-neutral: nothing here reads or names the active theme.
 */
import { reportError } from './uiErrors.js';

// Self-hosted, under 2 KB: two seconds of 64x64 black H.264 with no audio
// track, resolved next to this module so it follows STATIC_URL. Made with:
//   ffmpeg -f lavfi -i color=c=black:s=64x64:r=10:d=2 -c:v libx264 \
//     -profile:v baseline -level 3.0 -pix_fmt yuv420p -tune stillimage \
//     -movflags +faststart -an -map_metadata -1 keep-awake.mp4
const KEEP_AWAKE_VIDEO_PATH = './assets/keep-awake.mp4';

// The events that count as a user gesture (user activation) in the HTML
// spec. A finger tap activates only on `pointerup` and `touchend`, not on
// `pointerdown`, so all of these are listened to. Some browsers need one
// before they play a video or grant the lock.
const GESTURE_EVENTS = [
  'pointerdown',
  'pointerup',
  'touchend',
  'click',
  'keydown',
];

/**
 * Builds the fallback video: muted, looping, inline, and invisible.
 *
 * Chrome only keeps the screen on for a playing video that is at least 75%
 * on screen and covers at least 20% of the window, so a 1px or off-screen
 * video would not work. It is stretched over the whole window instead, with
 * opacity 0 and no pointer events, behind every other element. See
 * https://chromium.googlesource.com/chromium/src/+/main/third_party/blink/renderer/core/html/media/video_wake_lock.cc
 *
 * `prefers-reduced-motion` is not consulted: the video shows nothing.
 *
 * @returns {HTMLVideoElement}
 */
function createFallbackVideo() {
  const video = document.createElement('video');
  video.muted = true;
  video.loop = true;
  video.playsInline = true;
  // iOS reads the attributes, not only the properties, for inline autoplay.
  video.setAttribute('muted', '');
  video.setAttribute('playsinline', '');
  video.setAttribute('aria-hidden', 'true');
  video.setAttribute('disablepictureinpicture', '');
  video.setAttribute('disableremoteplayback', '');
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
 * neither the lock nor the video is running. The Wake Lock API needs a
 * secure context (HTTPS or localhost), so on a plain-http LAN address, or a
 * browser without it, a hidden looping video is played instead. If the lock
 * is granted later, the video is paused.
 *
 * Returns a function that removes the listeners, releases the lock and
 * removes the video. It also covers a request still in flight: a lock
 * granted after stop() is released, and no video is created.
 */
export function initKeepAwake() {
  let sentinel = null;
  let video = null;
  let pending = null;
  let stopped = false;

  const holdsLock = () => Boolean(sentinel && !sentinel.released);
  const isAwake = () => holdsLock() || Boolean(video && !video.paused);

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
        if (!stopped && document.visibilityState === 'visible') {
          attempt();
        }
      });
      sentinel = lock;
      return true;
    } catch (error) {
      reportError(error, {
        channel: 'silent',
        fallback: 'Screen wake lock refused; using the video fallback',
      });
      return false;
    }
  };

  const playVideo = async () => {
    if (!video) {
      video = createFallbackVideo();
      document.body.appendChild(video);
    }
    if (!video.paused) {
      return;
    }
    try {
      await video.play();
      if (stopped) {
        video?.pause();
      }
    } catch (error) {
      // Usually "needs a user gesture"; the next tap or key press tries again.
      reportError(error, {
        channel: 'silent',
        fallback: 'Keep-awake video blocked until the next tap',
      });
    }
  };

  const keepAwake = async () => {
    if (document.visibilityState !== 'visible' || holdsLock()) {
      return;
    }
    if (await requestLock()) {
      video?.pause();
      return;
    }
    if (!stopped) {
      await playVideo();
    }
  };

  // Gesture listeners are only needed while nothing keeps the screen on.
  const listenForGestures = (on) => {
    GESTURE_EVENTS.forEach((type) =>
      on
        ? document.addEventListener(type, attempt, { passive: true })
        : document.removeEventListener(type, attempt),
    );
  };

  // One attempt at a time, so a tap during the load request does not take
  // a second lock.
  function attempt() {
    pending ??= keepAwake().finally(() => {
      pending = null;
      if (!stopped) {
        listenForGestures(!isAwake());
      }
    });
    return pending;
  }

  const onVisibilityChange = () => {
    if (document.visibilityState === 'visible') {
      attempt();
    }
  };

  listenForGestures(true);
  document.addEventListener('visibilitychange', onVisibilityChange);
  attempt();

  return () => {
    stopped = true;
    listenForGestures(false);
    document.removeEventListener('visibilitychange', onVisibilityChange);
    sentinel?.release();
    sentinel = null;
    video?.pause();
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
