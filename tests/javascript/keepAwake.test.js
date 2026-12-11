// @vitest-environment jsdom
/**
 * Keep the screen awake, and the fullscreen button.
 *
 * A tablet used as a frame must not dim. initKeepAwake() asks for a screen
 * wake lock on load, again when the page becomes visible (the browser drops
 * the lock when the tab is hidden) or the lock is dropped while visible, and
 * on a tap or key press while neither the lock nor the video is running.
 * Where the Wake Lock API is missing or refuses (plain http on a LAN
 * address, old iOS), it plays a tiny muted, looping video instead.
 *
 * initFullscreenButton() shows #fullscreen-btn only when the browser has the
 * Fullscreen API, and the button enters and leaves fullscreen.
 */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { readFileSync } from 'fs';
import { resolve } from 'path';

const MODULE_PATH = '../../src/smplfrm/smplfrm/static/keepAwake.js';
const TEMPLATE_PATH = resolve(
  __dirname,
  '../../src/smplfrm/smplfrm/templates/index.html',
);

/** Lets queued promise callbacks run. */
async function flush() {
  for (let i = 0; i < 10; i += 1) {
    await Promise.resolve();
  }
}

function fakeSentinel() {
  const sentinel = new EventTarget();
  sentinel.released = false;
  sentinel.release = vi.fn(async () => {
    sentinel.released = true;
    sentinel.dispatchEvent(new Event('release'));
  });
  return sentinel;
}

function setVisibility(state) {
  Object.defineProperty(document, 'visibilityState', {
    configurable: true,
    get: () => state,
  });
  document.dispatchEvent(new Event('visibilitychange'));
}

function setWakeLock(value) {
  Object.defineProperty(navigator, 'wakeLock', {
    configurable: true,
    value,
  });
}

function tap() {
  document.dispatchEvent(new window.Event('pointerdown', { bubbles: true }));
}

function fallbackVideo() {
  return document.querySelector('video');
}

describe('initKeepAwake', () => {
  let mod;
  let stop;
  let playSpy;
  let pauseSpy;

  beforeEach(async () => {
    vi.resetModules();
    document.body.innerHTML = '';
    setVisibility('visible');
    // jsdom has no media playback; stand in for it.
    playSpy = vi
      .spyOn(window.HTMLMediaElement.prototype, 'play')
      .mockImplementation(function play() {
        Object.defineProperty(this, 'paused', {
          configurable: true,
          value: false,
        });
        return Promise.resolve();
      });
    pauseSpy = vi
      .spyOn(window.HTMLMediaElement.prototype, 'pause')
      .mockImplementation(function pause() {
        Object.defineProperty(this, 'paused', {
          configurable: true,
          value: true,
        });
      });
    vi.spyOn(console, 'debug').mockImplementation(() => {});
    mod = await import(MODULE_PATH);
  });

  afterEach(() => {
    stop?.();
    stop = undefined;
    setWakeLock(undefined);
    vi.restoreAllMocks();
  });

  it('holds a screen wake lock on load', async () => {
    const request = vi.fn(async () => fakeSentinel());
    setWakeLock({ request });

    stop = mod.initKeepAwake();
    await flush();

    expect(request).toHaveBeenCalledTimes(1);
    expect(request).toHaveBeenCalledWith('screen');
    expect(fallbackVideo()).toBeNull();
  });

  it('does not ask again on a tap while the lock is held', async () => {
    const request = vi.fn(async () => fakeSentinel());
    setWakeLock({ request });

    stop = mod.initKeepAwake();
    await flush();
    tap();
    await flush();

    expect(request).toHaveBeenCalledTimes(1);
  });

  it('asks for the lock again when the page is visible again', async () => {
    const sentinels = [];
    const request = vi.fn(async () => {
      const sentinel = fakeSentinel();
      sentinels.push(sentinel);
      return sentinel;
    });
    setWakeLock({ request });

    stop = mod.initKeepAwake();
    await flush();

    // The browser releases the lock when the tab is hidden.
    setVisibility('hidden');
    await sentinels[0].release();
    await flush();
    expect(request).toHaveBeenCalledTimes(1);

    setVisibility('visible');
    await flush();

    expect(request).toHaveBeenCalledTimes(2);
    expect(sentinels[1].released).toBe(false);
  });

  it('plays the hidden video when the Wake Lock API is missing', async () => {
    setWakeLock(undefined);

    stop = mod.initKeepAwake();
    await flush();

    const video = fallbackVideo();
    expect(video).not.toBeNull();
    expect(video.muted).toBe(true);
    expect(video.loop).toBe(true);
    expect(video.hasAttribute('playsinline')).toBe(true);
    expect(video.getAttribute('aria-hidden')).toBe('true');
    expect(video.src).toMatch(/\/assets\/keep-awake\.mp4$/);
    expect(playSpy).toHaveBeenCalledTimes(1);
  });

  it('keeps the video big enough for Chrome to count it, but unseen', async () => {
    setWakeLock(undefined);

    stop = mod.initKeepAwake();
    await flush();

    const { style } = fallbackVideo();
    expect(style.position).toBe('fixed');
    expect(style.width).toBe('100%');
    expect(style.height).toBe('100%');
    expect(style.opacity).toBe('0');
    expect(style.pointerEvents).toBe('none');
  });

  it('plays the video when the lock is refused', async () => {
    const request = vi.fn(async () => {
      throw new DOMException('denied', 'NotAllowedError');
    });
    setWakeLock({ request });

    stop = mod.initKeepAwake();
    await flush();

    expect(request).toHaveBeenCalledTimes(1);
    expect(playSpy).toHaveBeenCalledTimes(1);
  });

  it('retries the video on the first tap when play was blocked', async () => {
    setWakeLock(undefined);
    playSpy.mockImplementationOnce(() =>
      Promise.reject(new DOMException('needs a gesture', 'NotAllowedError')),
    );

    stop = mod.initKeepAwake();
    await flush();
    expect(playSpy).toHaveBeenCalledTimes(1);

    tap();
    await flush();

    expect(playSpy).toHaveBeenCalledTimes(2);
    expect(fallbackVideo().paused).toBe(false);
  });

  it('takes the lock when the page is shown again and stops the video', async () => {
    const request = vi
      .fn()
      .mockRejectedValueOnce(new DOMException('denied', 'NotAllowedError'))
      .mockImplementation(async () => fakeSentinel());
    setWakeLock({ request });

    stop = mod.initKeepAwake();
    await flush();
    expect(fallbackVideo().paused).toBe(false);

    setVisibility('hidden');
    setVisibility('visible');
    await flush();

    expect(request).toHaveBeenCalledTimes(2);
    expect(pauseSpy).toHaveBeenCalled();
    expect(fallbackVideo().paused).toBe(true);
  });

  it('retries the video on pointerup, the event a finger tap activates on', async () => {
    setWakeLock(undefined);
    playSpy.mockImplementationOnce(() =>
      Promise.reject(new DOMException('needs a gesture', 'NotAllowedError')),
    );

    stop = mod.initKeepAwake();
    await flush();
    document.dispatchEvent(new window.Event('pointerup', { bubbles: true }));
    await flush();

    expect(playSpy).toHaveBeenCalledTimes(2);
    expect(fallbackVideo().paused).toBe(false);
  });

  it('retries the video on a key press', async () => {
    setWakeLock(undefined);
    playSpy.mockImplementationOnce(() =>
      Promise.reject(new DOMException('needs a gesture', 'NotAllowedError')),
    );

    stop = mod.initKeepAwake();
    await flush();
    document.dispatchEvent(
      new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }),
    );
    await flush();

    expect(playSpy).toHaveBeenCalledTimes(2);
  });

  it('stops listening for taps once the video is running', async () => {
    const request = vi.fn(async () => {
      throw new DOMException('denied', 'NotAllowedError');
    });
    setWakeLock({ request });

    stop = mod.initKeepAwake();
    await flush();
    expect(fallbackVideo().paused).toBe(false);

    for (const type of ['pointerdown', 'pointerup', 'touchend', 'click']) {
      document.dispatchEvent(new window.Event(type, { bubbles: true }));
    }
    await flush();

    expect(request).toHaveBeenCalledTimes(1);
    expect(playSpy).toHaveBeenCalledTimes(1);
  });

  it('sends one request at a time when tapped before the first resolves', async () => {
    let grant;
    const request = vi.fn(
      () =>
        new Promise((resolve) => {
          grant = () => resolve(fakeSentinel());
        }),
    );
    setWakeLock({ request });

    stop = mod.initKeepAwake();
    tap();
    tap();
    await flush();
    expect(request).toHaveBeenCalledTimes(1);

    grant();
    await flush();
    tap();
    await flush();

    expect(request).toHaveBeenCalledTimes(1);
  });

  it('asks again when the browser drops the lock while the page is visible', async () => {
    const sentinels = [];
    const request = vi.fn(async () => {
      const sentinel = fakeSentinel();
      sentinels.push(sentinel);
      return sentinel;
    });
    setWakeLock({ request });

    stop = mod.initKeepAwake();
    await flush();
    await sentinels[0].release();
    await flush();

    expect(request).toHaveBeenCalledTimes(2);
    expect(sentinels[1].released).toBe(false);
  });

  it('releases a lock granted after stop() and creates no video', async () => {
    const sentinel = fakeSentinel();
    let grant;
    const request = vi.fn(
      () =>
        new Promise((resolve) => {
          grant = () => resolve(sentinel);
        }),
    );
    setWakeLock({ request });

    stop = mod.initKeepAwake();
    stop();
    stop = undefined;
    grant();
    await flush();

    expect(sentinel.release).toHaveBeenCalled();
    expect(request).toHaveBeenCalledTimes(1);
    expect(fallbackVideo()).toBeNull();
  });

  it('creates no video when a refusal arrives after stop()', async () => {
    let refuse;
    const request = vi.fn(
      () =>
        new Promise((_, reject) => {
          refuse = () => reject(new DOMException('denied', 'NotAllowedError'));
        }),
    );
    setWakeLock({ request });

    stop = mod.initKeepAwake();
    stop();
    stop = undefined;
    refuse();
    await flush();

    expect(fallbackVideo()).toBeNull();
    expect(playSpy).not.toHaveBeenCalled();
  });

  it('does nothing while the page is hidden', async () => {
    const request = vi.fn(async () => fakeSentinel());
    setWakeLock({ request });
    setVisibility('hidden');

    stop = mod.initKeepAwake();
    await flush();

    expect(request).not.toHaveBeenCalled();
  });

  it('stop() releases the lock and removes its listeners', async () => {
    const sentinel = fakeSentinel();
    const request = vi.fn(async () => sentinel);
    setWakeLock({ request });

    stop = mod.initKeepAwake();
    await flush();
    stop();
    stop = undefined;
    await flush();

    expect(sentinel.release).toHaveBeenCalled();
    setVisibility('visible');
    tap();
    await flush();
    expect(request).toHaveBeenCalledTimes(1);
  });
});

describe('initFullscreenButton', () => {
  let mod;
  let stop;
  let button;

  function setFullscreen({ enabled, element = null }) {
    Object.defineProperty(document, 'fullscreenEnabled', {
      configurable: true,
      value: enabled,
    });
    Object.defineProperty(document, 'fullscreenElement', {
      configurable: true,
      value: element,
    });
  }

  beforeEach(async () => {
    vi.resetModules();
    // The real template markup, so the test breaks if the button changes.
    const html = readFileSync(TEMPLATE_PATH, 'utf8');
    const match = html.match(
      /<button[^>]*id="fullscreen-btn"[\s\S]*?<\/button>/,
    );
    expect(match).not.toBeNull();
    document.body.innerHTML = match[0];
    button = document.getElementById('fullscreen-btn');
    document.documentElement.requestFullscreen = vi.fn(async () => {});
    document.exitFullscreen = vi.fn(async () => {});
    mod = await import(MODULE_PATH);
  });

  afterEach(() => {
    stop?.();
    stop = undefined;
    delete document.documentElement.requestFullscreen;
    delete document.exitFullscreen;
    vi.restoreAllMocks();
  });

  it('starts hidden in the markup, labelled for screen readers', () => {
    expect(button.tagName).toBe('BUTTON');
    expect(button.hidden).toBe(true);
    expect(button.getAttribute('aria-label')).toBe('Enter fullscreen');
  });

  it('stays hidden when the browser has no Fullscreen API', () => {
    setFullscreen({ enabled: false });

    stop = mod.initFullscreenButton();

    expect(button.hidden).toBe(true);
  });

  it('is shown and enters fullscreen on click', () => {
    setFullscreen({ enabled: true });

    stop = mod.initFullscreenButton();
    button.click();

    expect(button.hidden).toBe(false);
    expect(document.documentElement.requestFullscreen).toHaveBeenCalledTimes(1);
    expect(document.exitFullscreen).not.toHaveBeenCalled();
  });

  it('leaves fullscreen on click while fullscreen', () => {
    setFullscreen({ enabled: true, element: document.documentElement });

    stop = mod.initFullscreenButton();
    button.click();

    expect(document.exitFullscreen).toHaveBeenCalledTimes(1);
    expect(document.documentElement.requestFullscreen).not.toHaveBeenCalled();
  });

  it('follows fullscreen changes in its label and icon', () => {
    setFullscreen({ enabled: true });
    stop = mod.initFullscreenButton();
    const icon = button.querySelector('i');

    setFullscreen({ enabled: true, element: document.documentElement });
    document.dispatchEvent(new Event('fullscreenchange'));
    expect(button.getAttribute('aria-label')).toBe('Exit fullscreen');
    expect(icon.className).toBe('iconoir-collapse');

    setFullscreen({ enabled: true });
    document.dispatchEvent(new Event('fullscreenchange'));
    expect(button.getAttribute('aria-label')).toBe('Enter fullscreen');
    expect(icon.className).toBe('iconoir-expand');
  });

  it('shows a toast when the browser refuses fullscreen', async () => {
    setFullscreen({ enabled: true });
    vi.spyOn(console, 'error').mockImplementation(() => {});
    document.documentElement.requestFullscreen = vi.fn(async () => {
      throw new TypeError('Permissions check failed');
    });

    stop = mod.initFullscreenButton();
    button.click();
    await flush();

    expect(console.error).toHaveBeenCalledTimes(1);
    expect(document.getElementById('app-toast')?.textContent).toBe(
      'Fullscreen is not available here.',
    );
  });
});

describe('keep-awake wiring in init()', () => {
  const MAIN_PATH = '../../src/smplfrm/smplfrm/static/main.js';

  beforeEach(() => {
    vi.resetModules();
    vi.useFakeTimers();
    global.fetch = vi.fn(() =>
      Promise.resolve({
        ok: true,
        status: 200,
        headers: new Headers({ 'Content-Type': 'application/vnd.api+json' }),
        json: () => Promise.resolve({ data: null }),
      }),
    );
    // Real template markup with Django tags and scripts stripped.
    document.documentElement.innerHTML = readFileSync(TEMPLATE_PATH, 'utf8')
      .replace(/\{%.*?%\}/g, '')
      .replace(/\{\{.*?\}\}/g, '')
      .replace(/<script[\s\S]*?<\/script>/g, '');
    window.SMPL_CONFIG = {
      host: 'http://localhost',
      port: '8321',
      transitionInterval: 1000,
      refreshInterval: 3000,
      displayDate: false,
      displayClock: false,
      imageTransitionType: 'fade',
      imageZoomEffect: false,
      plugins: [],
    };
  });

  afterEach(() => {
    vi.doUnmock(MODULE_PATH);
    vi.useRealTimers();
    vi.restoreAllMocks();
    vi.resetModules();
  });

  it('starts keep-awake and the fullscreen button', async () => {
    const initKeepAwake = vi.fn();
    const initFullscreenButton = vi.fn();
    vi.doMock(MODULE_PATH, () => ({ initKeepAwake, initFullscreenButton }));

    const main = await import(MAIN_PATH);
    main.init();

    expect(initKeepAwake).toHaveBeenCalledTimes(1);
    expect(initFullscreenButton).toHaveBeenCalledTimes(1);
  });
});
