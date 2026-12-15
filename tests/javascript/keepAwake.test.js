// @vitest-environment jsdom
/**
 * Keep the screen awake, and the fullscreen button.
 *
 * A tablet used as a frame must not dim. initKeepAwake() asks for a screen
 * wake lock on load, again when the page becomes visible (the browser drops
 * the lock when the tab is hidden) or the lock is dropped while visible, and
 * on a tap or key press while neither the lock nor the video is running.
 * Where the Wake Lock API is missing or refuses (plain http on a LAN
 * address, old iOS), it plays a tiny silent video instead: never looping
 * (it is restarted by hand), muted until a tap allows sound, and paused
 * while the page is hidden.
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

// The events of one finger tap, in the order a browser sends them.
const TAP_EVENTS = ['pointerdown', 'pointerup', 'touchend', 'click'];

function tap() {
  for (const type of TAP_EVENTS) {
    document.dispatchEvent(new window.Event(type, { bubbles: true }));
  }
}

// Without a gesture both the unmuted and the muted play() are refused.
function blockPlayUntilTap(playSpy) {
  const refuse = () =>
    Promise.reject(new DOMException('needs a gesture', 'NotAllowedError'));
  playSpy.mockImplementationOnce(refuse).mockImplementationOnce(refuse);
}

const IDLE = {
  lock: 'none',
  video: 'none',
  videoProgress: null,
  videoMuted: null,
  videoLoop: null,
  videoVisible: null,
  videoPipExits: null,
};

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
    // WebKit blocks sleep only for unmuted, non-looping media with audio.
    expect(video.muted).toBe(false);
    expect(video.loop).toBe(false);
    expect(video.hasAttribute('loop')).toBe(false);
    expect(video.hasAttribute('muted')).toBe(false);
    expect(video.hasAttribute('playsinline')).toBe(true);
    expect(video.getAttribute('aria-hidden')).toBe('true');
    expect(video.src).toMatch(/\/assets\/keep-awake\.mp4$/);
    expect(playSpy).toHaveBeenCalledTimes(1);
  });

  it('never sets loop, and sends the video back before it ends', async () => {
    setWakeLock(undefined);

    stop = mod.initKeepAwake();
    await flush();
    const video = fallbackVideo();
    let time = 0.75;
    Object.defineProperty(video, 'currentTime', {
      configurable: true,
      get: () => time,
      set: (value) => {
        time = value;
      },
    });

    video.dispatchEvent(new Event('timeupdate'));
    expect(time).toBe(0.75);

    time = 1.25;
    video.dispatchEvent(new Event('timeupdate'));
    expect(time).toBe(0);

    expect(video.loop).toBe(false);
    expect(video.hasAttribute('loop')).toBe(false);
  });

  it('starts the video again if it reaches its end', async () => {
    setWakeLock(undefined);

    stop = mod.initKeepAwake();
    await flush();
    const video = fallbackVideo();
    Object.defineProperty(video, 'currentTime', {
      configurable: true,
      writable: true,
      value: 2,
    });
    video.pause();

    video.dispatchEvent(new Event('ended'));
    await flush();

    expect(video.currentTime).toBe(0);
    expect(playSpy).toHaveBeenCalledTimes(2);
    expect(video.paused).toBe(false);
    expect(video.loop).toBe(false);
  });

  it('plays muted until a tap allows sound, then unmutes', async () => {
    setWakeLock(undefined);
    // Sound needs a gesture; muted playback does not.
    playSpy.mockImplementationOnce(() =>
      Promise.reject(new DOMException('needs a gesture', 'NotAllowedError')),
    );

    stop = mod.initKeepAwake();
    await flush();
    const video = fallbackVideo();
    expect(playSpy).toHaveBeenCalledTimes(2);
    expect(video.muted).toBe(true);
    expect(video.paused).toBe(false);
    expect(mod.keepAwakeStatus()).toMatchObject({
      video: 'playing',
      videoMuted: true,
    });

    tap();
    await flush();

    expect(playSpy).toHaveBeenCalledTimes(3);
    expect(video.muted).toBe(false);
    expect(mod.keepAwakeStatus().videoMuted).toBe(false);

    // Once it plays with sound, taps no longer touch it.
    tap();
    await flush();
    expect(playSpy).toHaveBeenCalledTimes(3);
  });

  it('reports the video visible when it fills the window', async () => {
    setWakeLock(undefined);

    stop = mod.initKeepAwake();
    await flush();
    const video = fallbackVideo();
    vi.spyOn(video, 'getBoundingClientRect').mockReturnValue({
      left: 0,
      top: 0,
      right: window.innerWidth,
      bottom: window.innerHeight,
      width: window.innerWidth,
      height: window.innerHeight,
    });
    expect(mod.keepAwakeStatus().videoVisible).toBe(true);

    video.style.visibility = 'hidden';
    expect(mod.keepAwakeStatus().videoVisible).toBe(false);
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
    blockPlayUntilTap(playSpy);

    stop = mod.initKeepAwake();
    await flush();
    expect(playSpy).toHaveBeenCalledTimes(2);

    tap();
    await flush();

    expect(playSpy).toHaveBeenCalledTimes(3);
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
    blockPlayUntilTap(playSpy);

    stop = mod.initKeepAwake();
    await flush();
    document.dispatchEvent(new window.Event('pointerup', { bubbles: true }));
    await flush();

    expect(playSpy).toHaveBeenCalledTimes(3);
    expect(fallbackVideo().paused).toBe(false);
  });

  it('retries the video on a key press', async () => {
    setWakeLock(undefined);
    blockPlayUntilTap(playSpy);

    stop = mod.initKeepAwake();
    await flush();
    document.dispatchEvent(
      new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }),
    );
    await flush();

    expect(playSpy).toHaveBeenCalledTimes(3);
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

  describe('keepAwakeStatus', () => {
    it('reports nothing before keep-awake starts', () => {
      expect(mod.keepAwakeStatus()).toEqual(IDLE);
    });

    it('reports a held lock and no video', async () => {
      setWakeLock({ request: vi.fn(async () => fakeSentinel()) });

      stop = mod.initKeepAwake();
      await flush();

      expect(mod.keepAwakeStatus()).toMatchObject({
        lock: 'held',
        video: 'none',
      });
    });

    it('reports a refused lock by error name and a playing video', async () => {
      setWakeLock({
        request: vi.fn(async () => {
          throw new DOMException('denied', 'NotAllowedError');
        }),
      });

      stop = mod.initKeepAwake();
      await flush();
      Object.defineProperty(fallbackVideo(), 'currentTime', {
        configurable: true,
        value: 1.5,
      });

      expect(mod.keepAwakeStatus()).toEqual({
        lock: 'refused:NotAllowedError',
        video: 'playing',
        videoProgress: 'stalled',
        videoMuted: false,
        videoLoop: 'manual',
        videoVisible: false,
        videoPipExits: 0,
      });
    });

    it('reports a blocked video until a tap starts it', async () => {
      setWakeLock(undefined);
      blockPlayUntilTap(playSpy);

      stop = mod.initKeepAwake();
      await flush();
      expect(mod.keepAwakeStatus()).toMatchObject({
        lock: 'none',
        video: 'blocked:NotAllowedError',
      });

      tap();
      await flush();
      expect(mod.keepAwakeStatus().video).toBe('playing');
    });

    it('reports a media error by code', async () => {
      setWakeLock(undefined);

      stop = mod.initKeepAwake();
      await flush();
      const video = fallbackVideo();
      Object.defineProperty(video, 'error', {
        configurable: true,
        value: { code: 4 },
      });
      video.dispatchEvent(new Event('error'));

      expect(mod.keepAwakeStatus().video).toBe('error:4');
    });

    it('reports a paused video', async () => {
      setWakeLock(undefined);

      stop = mod.initKeepAwake();
      await flush();
      fallbackVideo().pause();

      expect(mod.keepAwakeStatus().video).toBe('paused');
    });

    it('keeps only letters of an error name', async () => {
      setWakeLock({
        request: vi.fn(async () => {
          const error = new Error('odd');
          error.name = 'Bad;name=<x>';
          throw error;
        }),
      });

      stop = mod.initKeepAwake();
      await flush();

      expect(mod.keepAwakeStatus().lock).toBe('refused:Badnamex');
    });

    it('reports nothing again after stop()', async () => {
      setWakeLock({ request: vi.fn(async () => fakeSentinel()) });

      stop = mod.initKeepAwake();
      await flush();
      stop();
      stop = undefined;

      expect(mod.keepAwakeStatus()).toEqual(IDLE);
    });

    it('stays with the running instance when an older one stops', async () => {
      setWakeLock({ request: vi.fn(async () => fakeSentinel()) });

      const stopFirst = mod.initKeepAwake();
      stop = mod.initKeepAwake();
      await flush();
      stopFirst();

      expect(mod.keepAwakeStatus().lock).toBe('held');
    });

    it('reports a media error with no code as error:0', async () => {
      setWakeLock(undefined);

      stop = mod.initKeepAwake();
      await flush();
      fallbackVideo().dispatchEvent(new Event('error'));

      expect(mod.keepAwakeStatus().video).toBe('error:0');
    });

    describe('video progress', () => {
      beforeEach(() => {
        vi.useFakeTimers({ toFake: ['Date'] });
        vi.setSystemTime(new Date('2026-12-12T10:00:00Z'));
      });

      afterEach(() => {
        vi.useRealTimers();
      });

      function setTime(video, value) {
        Object.defineProperty(video, 'currentTime', {
          configurable: true,
          writable: true,
          value,
        });
        video.dispatchEvent(new Event('timeupdate'));
      }

      it('is advancing while timeupdate shows the time moving', async () => {
        setWakeLock(undefined);
        stop = mod.initKeepAwake();
        await flush();
        const video = fallbackVideo();

        expect(mod.keepAwakeStatus().videoProgress).toBe('stalled');
        setTime(video, 0.25);
        expect(mod.keepAwakeStatus().videoProgress).toBe('advancing');
        // Reading twice in a row gives the same answer.
        expect(mod.keepAwakeStatus().videoProgress).toBe('advancing');
      });

      it('is stalled when the time has not moved for over 2 s', async () => {
        setWakeLock(undefined);
        stop = mod.initKeepAwake();
        await flush();
        const video = fallbackVideo();

        setTime(video, 0.25);
        vi.setSystemTime(new Date('2026-12-12T10:00:01.500Z'));
        setTime(video, 0.25);
        expect(mod.keepAwakeStatus().videoProgress).toBe('advancing');
        vi.setSystemTime(new Date('2026-12-12T10:00:02.500Z'));
        expect(mod.keepAwakeStatus().videoProgress).toBe('stalled');
      });

      it('is stalled for a paused video', async () => {
        setWakeLock(undefined);
        stop = mod.initKeepAwake();
        await flush();
        const video = fallbackVideo();
        setTime(video, 0.25);
        video.pause();

        expect(mod.keepAwakeStatus().videoProgress).toBe('stalled');
      });
    });
  });

  it('shares the gesture events with displayStatus.js, without pointerdown', () => {
    expect(mod.GESTURE_EVENTS).toEqual([
      'pointerup',
      'touchend',
      'click',
      'keydown',
    ]);
  });

  describe('one tap', () => {
    it('starts the video with sound within the tap, before any await', async () => {
      setWakeLock(undefined);
      blockPlayUntilTap(playSpy);
      stop = mod.initKeepAwake();
      await flush();
      const video = fallbackVideo();
      expect(video.paused).toBe(true);

      document.dispatchEvent(new window.Event('pointerup', { bubbles: true }));

      // Synchronously, with no flush: play() ran inside the event.
      expect(playSpy).toHaveBeenCalledTimes(3);
      expect(video.muted).toBe(false);
    });

    it('turns sound on with a single tap', async () => {
      setWakeLock(undefined);
      blockPlayUntilTap(playSpy);
      stop = mod.initKeepAwake();
      await flush();

      tap();
      await flush();

      const video = fallbackVideo();
      expect(video.paused).toBe(false);
      expect(video.muted).toBe(false);
      expect(mod.keepAwakeStatus()).toMatchObject({
        video: 'playing',
        videoMuted: false,
      });
    });

    it('ignores pointerdown, which gives no user activation', async () => {
      setWakeLock(undefined);
      blockPlayUntilTap(playSpy);
      stop = mod.initKeepAwake();
      await flush();

      document.dispatchEvent(
        new window.Event('pointerdown', { bubbles: true }),
      );
      await flush();

      expect(playSpy).toHaveBeenCalledTimes(2);
    });

    it('starts sound on a tap during a lock request still in flight', async () => {
      let refuse;
      setWakeLock({
        request: vi.fn(
          () =>
            new Promise((_, reject) => {
              refuse = () => reject(new DOMException('no', 'NotAllowedError'));
            }),
        ),
      });
      stop = mod.initKeepAwake();
      await flush();

      tap();
      expect(fallbackVideo().muted).toBe(false);
      expect(fallbackVideo().paused).toBe(false);
      refuse();
      await flush();
      expect(fallbackVideo().paused).toBe(false);
    });
  });

  describe('keepAwakeFromGesture', () => {
    it('starts the video with sound when nothing keeps the screen on', async () => {
      setWakeLock(undefined);
      blockPlayUntilTap(playSpy);
      stop = mod.initKeepAwake();
      await flush();

      mod.keepAwakeFromGesture();

      expect(playSpy).toHaveBeenCalledTimes(3);
      expect(fallbackVideo().muted).toBe(false);
    });

    it('does nothing while a wake lock is held', async () => {
      setWakeLock({ request: vi.fn(async () => fakeSentinel()) });
      stop = mod.initKeepAwake();
      await flush();

      mod.keepAwakeFromGesture();

      expect(fallbackVideo()).toBeNull();
      expect(playSpy).not.toHaveBeenCalled();
    });

    it('does nothing before keep-awake starts', () => {
      expect(() => mod.keepAwakeFromGesture()).not.toThrow();
      expect(playSpy).not.toHaveBeenCalled();
    });
  });

  describe('background and Picture in Picture', () => {
    it('turns Picture in Picture and AirPlay off on the video', async () => {
      setWakeLock(undefined);
      stop = mod.initKeepAwake();
      await flush();
      const video = fallbackVideo();

      expect(video.hasAttribute('disablepictureinpicture')).toBe(true);
      expect(video.disablePictureInPicture).toBe(true);
      expect(video.getAttribute('x-webkit-airplay')).toBe('deny');
    });

    it('pauses the video when the page is hidden, and plays it again when shown', async () => {
      setWakeLock(undefined);
      stop = mod.initKeepAwake();
      await flush();
      const video = fallbackVideo();

      setVisibility('hidden');
      expect(video.paused).toBe(true);

      setVisibility('visible');
      await flush();
      expect(video.paused).toBe(false);
    });

    it('pauses the video on pagehide', async () => {
      setWakeLock(undefined);
      stop = mod.initKeepAwake();
      await flush();

      window.dispatchEvent(new Event('pagehide'));

      expect(fallbackVideo().paused).toBe(true);
    });

    it('pauses when the page is hidden while play() is still running', async () => {
      setWakeLock(undefined);
      let finishPlay;
      playSpy.mockImplementationOnce(function play() {
        Object.defineProperty(this, 'paused', {
          configurable: true,
          value: false,
        });
        return new Promise((resolve) => {
          finishPlay = resolve;
        });
      });
      stop = mod.initKeepAwake();
      await flush();

      Object.defineProperty(document, 'visibilityState', {
        configurable: true,
        get: () => 'hidden',
      });
      finishPlay();
      await flush();

      expect(fallbackVideo().paused).toBe(true);
    });

    it('undoes Picture in Picture and counts it', async () => {
      setWakeLock(undefined);
      stop = mod.initKeepAwake();
      await flush();
      const video = fallbackVideo();
      const exit = vi.fn(() => Promise.resolve());
      Object.defineProperty(document, 'pictureInPictureElement', {
        configurable: true,
        get: () => video,
      });
      document.exitPictureInPicture = exit;

      try {
        video.dispatchEvent(new Event('enterpictureinpicture'));

        expect(exit).toHaveBeenCalledTimes(1);
        expect(video.paused).toBe(true);
        expect(mod.keepAwakeStatus().videoPipExits).toBe(1);
      } finally {
        delete document.pictureInPictureElement;
        delete document.exitPictureInPicture;
      }
    });

    it('sets the WebKit presentation mode back to inline', async () => {
      setWakeLock(undefined);
      stop = mod.initKeepAwake();
      await flush();
      const video = fallbackVideo();
      let mode = 'picture-in-picture';
      Object.defineProperty(video, 'webkitPresentationMode', {
        configurable: true,
        get: () => mode,
      });
      video.webkitSetPresentationMode = vi.fn((next) => {
        mode = next;
      });

      video.dispatchEvent(new Event('webkitpresentationmodechanged'));

      expect(video.webkitSetPresentationMode).toHaveBeenCalledWith('inline');
      expect(video.paused).toBe(true);
      expect(mod.keepAwakeStatus().videoPipExits).toBe(1);
    });

    it('ignores a presentation change to inline', async () => {
      setWakeLock(undefined);
      stop = mod.initKeepAwake();
      await flush();
      const video = fallbackVideo();
      Object.defineProperty(video, 'webkitPresentationMode', {
        configurable: true,
        get: () => 'inline',
      });

      video.dispatchEvent(new Event('webkitpresentationmodechanged'));

      expect(video.paused).toBe(false);
      expect(mod.keepAwakeStatus().videoPipExits).toBe(0);
    });

    it('does not throw when the browser refuses to leave Picture in Picture', async () => {
      setWakeLock(undefined);
      stop = mod.initKeepAwake();
      await flush();
      const video = fallbackVideo();
      Object.defineProperty(video, 'webkitPresentationMode', {
        configurable: true,
        get: () => 'picture-in-picture',
      });
      video.webkitSetPresentationMode = () => {
        throw new DOMException('no', 'InvalidStateError');
      };

      expect(() =>
        video.dispatchEvent(new Event('webkitpresentationmodechanged')),
      ).not.toThrow();
      expect(video.paused).toBe(true);
    });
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

  describe('with keep-awake running', () => {
    let stopAwake;
    let order;

    beforeEach(() => {
      order = [];
      vi.spyOn(window.HTMLMediaElement.prototype, 'play').mockImplementation(
        function play() {
          order.push(this.muted ? 'play-muted' : 'play-sound');
          Object.defineProperty(this, 'paused', {
            configurable: true,
            value: false,
          });
          return Promise.resolve();
        },
      );
      vi.spyOn(window.HTMLMediaElement.prototype, 'pause').mockImplementation(
        function pause() {
          Object.defineProperty(this, 'paused', {
            configurable: true,
            value: true,
          });
        },
      );
      vi.spyOn(console, 'debug').mockImplementation(() => {});
      document.documentElement.requestFullscreen = vi.fn(async () => {
        order.push('fullscreen');
      });
      setVisibility('visible');
      setFullscreen({ enabled: true });
    });

    afterEach(() => {
      stopAwake?.();
      stopAwake = undefined;
      setWakeLock(undefined);
    });

    it('starts the video with sound before asking for fullscreen', async () => {
      setWakeLock(undefined);
      stopAwake = mod.initKeepAwake();
      await flush();
      // Nothing keeps the screen on with sound yet.
      fallbackVideo().pause();
      order.length = 0;

      stop = mod.initFullscreenButton();
      button.click();

      expect(order.slice(0, 2)).toEqual(['play-sound', 'fullscreen']);
      expect(fallbackVideo().muted).toBe(false);
    });

    it('only toggles fullscreen while a wake lock is held', async () => {
      setWakeLock({ request: vi.fn(async () => fakeSentinel()) });
      stopAwake = mod.initKeepAwake();
      await flush();

      stop = mod.initFullscreenButton();
      button.click();

      expect(order).toEqual(['fullscreen']);
      expect(fallbackVideo()).toBeNull();
    });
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
    // keepAwakeStatus is read by displayStatus.js for the image requests.
    const keepAwakeStatus = vi.fn(() => ({ lock: 'none', video: 'none' }));
    vi.doMock(MODULE_PATH, () => ({
      GESTURE_EVENTS: ['pointerup'],
      initKeepAwake,
      initFullscreenButton,
      keepAwakeStatus,
    }));

    const main = await import(MAIN_PATH);
    main.init();

    expect(initKeepAwake).toHaveBeenCalledTimes(1);
    expect(initFullscreenButton).toHaveBeenCalledTimes(1);
  });

  it('starts no wake lock or video when the frame has keep-awake off', async () => {
    document.body.dataset.keepAwake = 'false';
    const request = vi.fn(() => new Promise(() => {}));
    Object.defineProperty(navigator, 'wakeLock', {
      configurable: true,
      value: { request },
    });
    const STATUS_PATH = '../../src/smplfrm/smplfrm/static/displayStatus.js';
    const initDisplayStatus = vi.fn();
    vi.doMock(STATUS_PATH, () => ({
      initDisplayStatus,
      displayStatusHeaders: vi.fn(() => ({})),
    }));

    try {
      const main = await import(MAIN_PATH);
      main.init();
      await vi.advanceTimersByTimeAsync(5000);
      document.dispatchEvent(new Event('pointerup'));
      await vi.advanceTimersByTimeAsync(0);

      expect(request).not.toHaveBeenCalled();
      expect(document.querySelector('video')).toBeNull();
      expect(initDisplayStatus).toHaveBeenCalledWith({ keepAwake: false });
    } finally {
      vi.doUnmock(STATUS_PATH);
      delete navigator.wakeLock;
    }
  });

  it('sends the display status header on the images request', async () => {
    const STATUS_PATH = '../../src/smplfrm/smplfrm/static/displayStatus.js';
    const initDisplayStatus = vi.fn();
    const displayStatusHeaders = vi.fn(() => ({
      'X-Smplfrm-Display': 'lock=none',
    }));
    vi.doMock(STATUS_PATH, () => ({ initDisplayStatus, displayStatusHeaders }));

    try {
      const main = await import(MAIN_PATH);
      main.init();
      await vi.advanceTimersByTimeAsync(0);

      expect(initDisplayStatus).toHaveBeenCalledTimes(1);
      const call = global.fetch.mock.calls.find(([url]) =>
        String(url).includes('images?sort=display_priority'),
      );
      expect(call[1].headers).toMatchObject({
        'X-Smplfrm-Display': 'lock=none',
      });
      expect(displayStatusHeaders).toHaveBeenCalledWith(call[0]);
    } finally {
      vi.doUnmock(STATUS_PATH);
    }
  });

  it('sends the display status header on the images_metadata request', async () => {
    const STATUS_PATH = '../../src/smplfrm/smplfrm/static/displayStatus.js';
    const displayStatusHeaders = vi.fn(() => ({
      'X-Smplfrm-Display': 'lock=none',
    }));
    vi.doMock(STATUS_PATH, () => ({
      initDisplayStatus: vi.fn(),
      displayStatusHeaders,
    }));
    window.SMPL_CONFIG.displayDate = true;

    try {
      const main = await import(MAIN_PATH);
      await main.refreshPhotoOverlay('abc123');

      const call = global.fetch.mock.calls.find(([url]) =>
        String(url).includes('images_metadata?filter[image]=abc123'),
      );
      expect(call[1].headers).toMatchObject({
        'X-Smplfrm-Display': 'lock=none',
      });
      expect(displayStatusHeaders).toHaveBeenCalledWith(call[0]);
    } finally {
      vi.doUnmock(STATUS_PATH);
    }
  });
});
