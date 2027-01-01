// @vitest-environment jsdom
/**
 * Live settings: a running frame reloads when its settings change.
 *
 * The frame reads its settings_version once at load as a baseline and every
 * 60 s after. A new value makes a reload due, and the reload happens at the
 * next photo change. While the settings window is open the reload waits and
 * the window says "Settings changed elsewhere" with a Reload now button.
 * After the window closes, the next photo change reloads. A window left with
 * no input for 10 minutes is closed for the user. After a save from this
 * window no notice is shown, because closing it reloads anyway.
 *
 * The first part drives startLiveSettings() directly; the second runs
 * main.js init() on the real template, so the photo cycle, the settings
 * window and the API reads are the ones the frame uses.
 */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { readFileSync } from 'fs';
import { resolve } from 'path';

const TEMPLATE_PATH = resolve(
  __dirname,
  '../../src/smplfrm/smplfrm/templates/index.html',
);
const LIVE_PATH = '../../src/smplfrm/smplfrm/static/liveSettings.js';
const MAIN_PATH = '../../src/smplfrm/smplfrm/static/main.js';

/** The real template body, Django tags and scripts removed. */
function templateBody() {
  const raw = readFileSync(TEMPLATE_PATH, 'utf-8')
    .replace(/\{%.*?%\}/g, '')
    .replace(/\{\{.*?\}\}/g, '')
    .replace(/<script[\s\S]*?<\/script>/g, '');
  return raw.match(/<body[^>]*>([\s\S]*)<\/body>/)[1];
}

/** Lets queued promise callbacks run. */
async function flush() {
  for (let i = 0; i < 20; i += 1) {
    await Promise.resolve();
  }
}

/** Moves fake time forward and lets the reads it starts settle. */
async function advance(ms) {
  await vi.advanceTimersByTimeAsync(ms);
  await flush();
}

const MINUTE = 60000;

describe('startLiveSettings', () => {
  let live;
  let versions;
  let readVersion;
  let reload;
  let closeWindow;
  let modal;
  let controller;

  function notice() {
    return document.getElementById('settings-changed-notice');
  }

  function openWindow() {
    modal.classList.add('open');
    modal.dataset.changesSaved = 'false';
    controller.windowOpened();
  }

  function closeTheWindow() {
    modal.classList.remove('open');
    controller.windowClosed();
  }

  async function start() {
    controller = live.startLiveSettings({
      readVersion,
      modal,
      closeWindow,
      reload,
    });
    await flush();
  }

  beforeEach(async () => {
    vi.useFakeTimers();
    vi.resetModules();
    document.body.innerHTML = templateBody();
    modal = document.getElementById('settings-modal');
    versions = ['v1'];
    readVersion = vi.fn(async () =>
      versions.length > 1 ? versions.shift() : versions[0],
    );
    reload = vi.fn();
    closeWindow = vi.fn(() => closeTheWindow());
    live = await import(LIVE_PATH);
  });

  afterEach(() => {
    controller?.stop();
    vi.useRealTimers();
  });

  describe('while the page holds no login', () => {
    let signedIn;

    async function startWithLogin() {
      controller = live.startLiveSettings({
        readVersion,
        modal,
        closeWindow,
        reload,
        hasSession: () => signedIn,
      });
      await flush();
    }

    beforeEach(() => {
      signedIn = false;
      versions = ['v1', 'v2'];
    });

    it('keeps the notice hidden over the login and setup screens', async () => {
      await startWithLogin();
      openWindow();
      await advance(live.SETTINGS_CHECK_MS);

      expect(notice().hidden).toBe(true);
    });

    it('shows the notice once the login exists', async () => {
      await startWithLogin();
      openWindow();
      await advance(live.SETTINGS_CHECK_MS);

      signedIn = true;
      controller.sessionChanged();

      expect(notice().hidden).toBe(false);
    });

    it('hides the notice again when the login ends', async () => {
      signedIn = true;
      await startWithLogin();
      openWindow();
      await advance(live.SETTINGS_CHECK_MS);
      expect(notice().hidden).toBe(false);

      signedIn = false;
      controller.sessionChanged();

      expect(notice().hidden).toBe(true);
    });

    it('shows no notice after a login when no reload waits', async () => {
      versions = ['v1'];
      await startWithLogin();
      openWindow();
      await advance(live.SETTINGS_CHECK_MS);

      signedIn = true;
      controller.sessionChanged();

      expect(notice().hidden).toBe(true);
    });

    it('still reloads at the next photo change after the window closes', async () => {
      await startWithLogin();
      openWindow();
      await advance(live.SETTINGS_CHECK_MS);
      closeTheWindow();

      expect(controller.reloadAtPhotoChange()).toBe(true);
    });
  });

  it('takes the first read as the baseline and does nothing while it holds', async () => {
    await start();
    await advance(5 * MINUTE);

    expect(readVersion).toHaveBeenCalled();
    expect(controller.reloadAtPhotoChange()).toBe(false);
    expect(reload).not.toHaveBeenCalled();
  });

  it('reloads at the next photo change after a new version, not before', async () => {
    versions = ['v1', 'v2'];
    await start();
    await advance(live.SETTINGS_CHECK_MS);

    expect(reload).not.toHaveBeenCalled();
    expect(controller.reloadAtPhotoChange()).toBe(true);
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('reads the version at most 10 times in 10 minutes', async () => {
    await start();
    await advance(10 * MINUTE - 1);

    expect(readVersion).toHaveBeenCalledTimes(10);
  });

  it('keeps the baseline through a failed read', async () => {
    versions = ['v1', undefined, 'v1'];
    await start();
    await advance(2 * live.SETTINGS_CHECK_MS);

    expect(controller.reloadAtPhotoChange()).toBe(false);
  });

  it('takes the next good read as the baseline when the first one fails', async () => {
    versions = [undefined, 'v1', 'v1'];
    await start();
    await advance(2 * live.SETTINGS_CHECK_MS);

    expect(controller.reloadAtPhotoChange()).toBe(false);
  });

  it('stops checking when the frame no longer exists', async () => {
    versions = ['v1', null];
    await start();
    await advance(live.SETTINGS_CHECK_MS);
    const reads = readVersion.mock.calls.length;
    await advance(5 * live.SETTINGS_CHECK_MS);

    expect(readVersion).toHaveBeenCalledTimes(reads);
    expect(controller.reloadAtPhotoChange()).toBe(false);
  });

  it('holds the reload while the settings window is open and shows the notice', async () => {
    versions = ['v1', 'v2'];
    await start();
    openWindow();
    expect(notice().hidden).toBe(true);

    await advance(live.SETTINGS_CHECK_MS);

    expect(notice().hidden).toBe(false);
    expect(notice().textContent).toContain('Settings changed elsewhere');
    expect(controller.reloadAtPhotoChange()).toBe(false);
    expect(reload).not.toHaveBeenCalled();
  });

  it('shows the notice when the window opens after the change', async () => {
    versions = ['v1', 'v2'];
    await start();
    await advance(live.SETTINGS_CHECK_MS);
    openWindow();

    expect(notice().hidden).toBe(false);
    expect(controller.reloadAtPhotoChange()).toBe(false);
  });

  it('reloads at once on Reload now', async () => {
    versions = ['v1', 'v2'];
    await start();
    openWindow();
    await advance(live.SETTINGS_CHECK_MS);

    document.getElementById('settings-reload-now').click();

    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('reloads at the next photo change after the window closes', async () => {
    versions = ['v1', 'v2'];
    await start();
    openWindow();
    await advance(live.SETTINGS_CHECK_MS);

    closeTheWindow();

    expect(notice().hidden).toBe(true);
    expect(reload).not.toHaveBeenCalled();
    expect(controller.reloadAtPhotoChange()).toBe(true);
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('closes an idle window after 10 minutes, then reloads at the next photo', async () => {
    versions = ['v1', 'v2'];
    await start();
    openWindow();
    await advance(live.SETTINGS_CHECK_MS);

    await advance(live.SETTINGS_IDLE_CLOSE_MS - 1);
    expect(closeWindow).not.toHaveBeenCalled();

    await advance(1);
    expect(closeWindow).toHaveBeenCalledTimes(1);
    expect(modal.classList.contains('open')).toBe(false);
    expect(controller.reloadAtPhotoChange()).toBe(true);
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it.each(['pointerdown', 'pointermove', 'keydown', 'touchstart'])(
    'starts the idle wait again on %s in the window',
    async (type) => {
      versions = ['v1', 'v2'];
      await start();
      openWindow();
      await advance(live.SETTINGS_CHECK_MS);

      await advance(live.SETTINGS_IDLE_CLOSE_MS - 1000);
      modal.dispatchEvent(new Event(type, { bubbles: true }));
      await advance(live.SETTINGS_IDLE_CLOSE_MS - 1000);
      expect(closeWindow).not.toHaveBeenCalled();

      await advance(1000);
      expect(closeWindow).toHaveBeenCalledTimes(1);
    },
  );

  it('does not close an idle window when no reload is due', async () => {
    await start();
    openWindow();
    await advance(2 * live.SETTINGS_IDLE_CLOSE_MS);

    expect(closeWindow).not.toHaveBeenCalled();
  });

  it('shows no notice after a save from this window', async () => {
    versions = ['v1', 'v2'];
    await start();
    openWindow();
    modal.dataset.changesSaved = 'true';
    await advance(live.SETTINGS_CHECK_MS);

    expect(notice().hidden).toBe(true);
    expect(controller.reloadAtPhotoChange()).toBe(false);
  });
});

describe('the frame page with live settings', () => {
  let main;
  let version;
  let touchEnabled;
  let images;

  function jsonResponse(body) {
    return {
      ok: true,
      status: 200,
      headers: new Headers({ 'Content-Type': 'application/vnd.api+json' }),
      json: () => Promise.resolve(body),
    };
  }

  function route(url) {
    if (url.includes('/api/v1/frame_states?filter[frame]=frame-1')) {
      return jsonResponse({
        data: [
          {
            type: 'frame_states',
            id: 'state-1',
            attributes: { state: 'pending', settings_version: version },
          },
        ],
      });
    }
    if (url.includes('/api/v1/frames/frame-1')) {
      return jsonResponse({
        data: {
          type: 'frames',
          id: 'frame-1',
          attributes: { keep_awake: true, touch_enabled: touchEnabled },
        },
      });
    }
    if (url.includes('/api/v1/images?')) {
      return jsonResponse({
        data: images.map((id) => ({
          type: 'images',
          id,
          attributes: { name: `${id}.jpg` },
        })),
        meta: { pagination: { count: images.length, pages: 1, page: 1 } },
      });
    }
    return jsonResponse({ data: null });
  }

  function shownImageIds() {
    return [...document.querySelectorAll('#image-container img')].map((img) =>
      img.getAttribute('image-id'),
    );
  }

  beforeEach(async () => {
    vi.useFakeTimers();
    vi.resetModules();
    version = 'v1';
    touchEnabled = false;
    images = ['img-1', 'img-2', 'img-3', 'img-4', 'img-5'];
    document.body.innerHTML = templateBody();
    document.body.dataset.frameId = 'frame-1';
    document.body.dataset.keepAwake = 'false';
    global.fetch = vi.fn(async (url) => route(String(url)));
    // Opening the settings window loads a config this fake API lacks.
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.stubGlobal('location', { reload: vi.fn() });
    // A photo "loads" on the next tick, as soon as its handler is set.
    vi.stubGlobal(
      'Image',
      class {
        constructor() {
          const img = document.createElement('img');
          setTimeout(() => img.onload?.(), 0);
          return img;
        }
      },
    );
    window.SMPL_CONFIG = {
      transitionInterval: 1000,
      refreshInterval: 30000,
      host: 'http://localhost',
      port: '8321',
      displayDate: false,
      displayClock: false,
      imageZoomEffect: false,
      imageTransitionType: 'fade',
      plugins: [],
    };
    main = await import(MAIN_PATH);
    main.init();
    await advance(0);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it('reads touch_enabled from the frames API', () => {
    expect(
      global.fetch.mock.calls.some(([url]) =>
        String(url).includes('/api/v1/frames/frame-1'),
      ),
    ).toBe(true);
    expect(main.frameTraits.touchEnabled).toBe(false);
  });

  it('reloads at the photo change after a new version, never mid-photo', async () => {
    version = 'v2';
    await advance(60000);
    expect(location.reload).not.toHaveBeenCalled();

    // The next photo change after the check falls inside one refresh interval.
    await advance(30000);
    expect(location.reload).toHaveBeenCalledTimes(1);
  });

  it('keeps showing photos while the settings window is open, then reloads after it closes', async () => {
    document.getElementById('logo-icon').click();
    version = 'v2';
    await advance(60000);
    const before = shownImageIds();

    await advance(30000);
    expect(location.reload).not.toHaveBeenCalled();
    expect(shownImageIds()).not.toEqual(before);
    expect(document.getElementById('settings-changed-notice').hidden).toBe(
      false,
    );

    document.getElementById('close-modal').click();
    await advance(30000);
    expect(location.reload).toHaveBeenCalledTimes(1);
  });
});
