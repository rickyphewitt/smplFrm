// @vitest-environment jsdom
/**
 * The X-Smplfrm-Display status header.
 *
 * The frame tells the server, on its image requests, whether it holds a
 * wake lock, whether the fallback video plays and moves, and whether it is
 * fullscreen and visible. The server logs it per display, so an owner can
 * see why a screen went to sleep. iPad Safari sends a Mac User-Agent, so the
 * page has to say this itself.
 */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';

const MODULE_PATH = '../../src/smplfrm/smplfrm/static/displayStatus.js';
const KEEP_AWAKE_PATH = '../../src/smplfrm/smplfrm/static/keepAwake.js';

function parse(header) {
  return Object.fromEntries(header.split(';').map((pair) => pair.split('=')));
}

function setProperty(target, name, value) {
  Object.defineProperty(target, name, { configurable: true, value });
}

describe('displayStatus', () => {
  let mod;
  let stop;
  let keepAwake;

  beforeEach(async () => {
    vi.resetModules();
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-12-12T10:00:00Z'));
    keepAwake = {
      lock: 'none',
      video: 'none',
      videoTime: null,
      videoMuted: null,
      videoLoop: null,
      videoVisible: null,
    };
    vi.doMock(KEEP_AWAKE_PATH, () => ({
      keepAwakeStatus: () => ({ ...keepAwake }),
    }));
    setProperty(window, 'isSecureContext', false);
    setProperty(navigator, 'wakeLock', undefined);
    setProperty(document, 'fullscreenElement', null);
    setProperty(document, 'visibilityState', 'visible');
    setProperty(window, 'matchMedia', (query) => ({
      matches: query === '(display-mode: browser)',
    }));
    mod = await import(MODULE_PATH);
  });

  afterEach(() => {
    stop?.();
    stop = undefined;
    vi.doUnmock(KEEP_AWAKE_PATH);
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  describe('buildDisplayStatus', () => {
    it('lists every field in a fixed order', () => {
      expect(
        mod
          .buildDisplayStatus()
          .split(';')
          .map((pair) => pair.split('=')[0]),
      ).toEqual([
        'secure_context',
        'wake_lock_api',
        'lock',
        'video',
        'video_time',
        'video_muted',
        'video_loop',
        'video_visible',
        'fullscreen',
        'standalone',
        'visibility',
        'gesture_age',
      ]);
    });

    it('describes a plain-http iPad playing the video in fullscreen', () => {
      keepAwake = {
        lock: 'none',
        video: 'playing',
        videoTime: 0.4,
        videoMuted: false,
        videoLoop: 'manual',
        videoVisible: true,
      };
      setProperty(document, 'fullscreenElement', document.documentElement);

      expect(parse(mod.buildDisplayStatus())).toEqual({
        secure_context: '0',
        wake_lock_api: '0',
        lock: 'none',
        video: 'playing',
        video_time: 'advancing',
        video_muted: '0',
        video_loop: 'manual',
        video_visible: '1',
        fullscreen: '1',
        standalone: 'browser',
        visibility: 'visible',
        gesture_age: 'none',
      });
    });

    it('describes a secure page holding the lock', () => {
      setProperty(window, 'isSecureContext', true);
      setProperty(navigator, 'wakeLock', { request: vi.fn() });
      keepAwake = { lock: 'held', video: 'none', videoTime: null };

      expect(parse(mod.buildDisplayStatus())).toMatchObject({
        secure_context: '1',
        wake_lock_api: '1',
        lock: 'held',
        video: 'none',
        video_time: 'none',
        video_muted: 'none',
        video_loop: 'none',
        video_visible: 'none',
      });
    });

    it('says whether the video time moved since the last request', () => {
      keepAwake = { lock: 'none', video: 'playing', videoTime: 0.5 };
      mod.buildDisplayStatus();

      keepAwake.videoTime = 1.2;
      expect(parse(mod.buildDisplayStatus()).video_time).toBe('advancing');

      expect(parse(mod.buildDisplayStatus()).video_time).toBe('stalled');
    });

    it('calls a video at time zero stalled on the first request', () => {
      keepAwake = { lock: 'none', video: 'playing', videoTime: 0 };
      expect(parse(mod.buildDisplayStatus()).video_time).toBe('stalled');
    });

    it('reports the display mode of a home-screen install', () => {
      setProperty(window, 'matchMedia', (query) => ({
        matches: query === '(display-mode: fullscreen)',
      }));
      expect(parse(mod.buildDisplayStatus()).standalone).toBe('fullscreen');
    });

    it('reports an iOS home-screen page as standalone', () => {
      setProperty(window, 'matchMedia', () => ({ matches: false }));
      setProperty(navigator, 'standalone', true);
      expect(parse(mod.buildDisplayStatus()).standalone).toBe('standalone');
      setProperty(navigator, 'standalone', undefined);
    });

    it('reports a hidden page', () => {
      setProperty(document, 'visibilityState', 'hidden');
      expect(parse(mod.buildDisplayStatus()).visibility).toBe('hidden');
    });

    it('counts whole seconds since the last tap or key press', () => {
      stop = mod.initDisplayStatus();
      document.dispatchEvent(new Event('pointerup'));
      vi.advanceTimersByTime(42_900);
      expect(parse(mod.buildDisplayStatus()).gesture_age).toBe('42');

      document.dispatchEvent(new Event('keydown'));
      expect(parse(mod.buildDisplayStatus()).gesture_age).toBe('0');
    });

    it('stops counting gestures after stop()', () => {
      stop = mod.initDisplayStatus();
      stop();
      stop = undefined;
      document.dispatchEvent(new Event('pointerup'));
      expect(parse(mod.buildDisplayStatus()).gesture_age).toBe('none');
    });
  });

  describe('displayStatusHeaders', () => {
    it('adds the header to a same-origin request', () => {
      const url = `${window.location.origin}/api/v1/images`;
      const headers = mod.displayStatusHeaders(url);
      expect(Object.keys(headers)).toEqual(['X-Smplfrm-Display']);
      expect(headers['X-Smplfrm-Display']).toBe(mod.buildDisplayStatus());
    });

    it('adds nothing to a cross-origin request', () => {
      // A custom header needs a CORS preflight, which smplFrm does not
      // answer, so it would break the request when SMPL_FRM_HOST names
      // another address than the one the page was opened at.
      expect(
        mod.displayStatusHeaders('http://192.168.1.5:8321/api/v1/images'),
      ).toEqual({});
    });

    it('adds nothing for a URL it cannot parse', () => {
      expect(mod.displayStatusHeaders('http://[bad')).toEqual({});
    });

    it('keeps the header short and plain ASCII', () => {
      keepAwake = {
        lock: 'refused:NotAllowedError',
        video: 'blocked:NotAllowedError',
        videoTime: 0,
      };
      const value = mod.displayStatusHeaders(`${window.location.origin}/x`)[
        'X-Smplfrm-Display'
      ];
      expect(value.length).toBeLessThan(512);
      expect(value).toMatch(/^[\x21-\x7e]+$/);
    });
  });
});
