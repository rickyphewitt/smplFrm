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
import { readFileSync } from 'fs';
import { resolve } from 'path';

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
      videoProgress: null,
      videoMuted: null,
      videoLoop: null,
      videoVisible: null,
      videoPipExits: null,
    };
    vi.doMock(KEEP_AWAKE_PATH, () => ({
      GESTURE_EVENTS: ['pointerup', 'touchend', 'click', 'keydown'],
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
        'video_pip',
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
        videoProgress: 'advancing',
        videoMuted: false,
        videoLoop: 'manual',
        videoVisible: true,
        videoPipExits: 0,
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
        video_pip: '0',
        fullscreen: '1',
        standalone: 'browser',
        visibility: 'visible',
        gesture_age: 'none',
      });
    });

    it('describes a secure page holding the lock', () => {
      setProperty(window, 'isSecureContext', true);
      setProperty(navigator, 'wakeLock', { request: vi.fn() });
      keepAwake = { ...keepAwake, lock: 'held' };

      expect(parse(mod.buildDisplayStatus())).toMatchObject({
        secure_context: '1',
        wake_lock_api: '1',
        lock: 'held',
        video: 'none',
        video_time: 'none',
        video_muted: 'none',
        video_loop: 'none',
        video_visible: 'none',
        video_pip: 'none',
      });
    });

    it('passes on video progress as keep-awake reports it', () => {
      keepAwake = { ...keepAwake, video: 'playing', videoProgress: 'stalled' };
      expect(parse(mod.buildDisplayStatus()).video_time).toBe('stalled');
    });

    it('gives the same string when built twice in a row', () => {
      keepAwake = {
        ...keepAwake,
        video: 'playing',
        videoProgress: 'advancing',
      };
      expect(mod.buildDisplayStatus()).toBe(mod.buildDisplayStatus());
    });

    it('reports Picture in Picture exits as a whole count', () => {
      keepAwake = { ...keepAwake, videoPipExits: 3 };
      expect(parse(mod.buildDisplayStatus()).video_pip).toBe('3');
      keepAwake = { ...keepAwake, videoPipExits: 1e12 };
      expect(parse(mod.buildDisplayStatus()).video_pip).toBe('9999999');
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

    it.each(['pointerup', 'touchend', 'click', 'keydown'])(
      'counts %s as a gesture',
      (type) => {
        stop = mod.initDisplayStatus();
        document.dispatchEvent(new Event(type));
        vi.advanceTimersByTime(5_000);
        expect(parse(mod.buildDisplayStatus()).gesture_age).toBe('5');
      },
    );

    it('does not count pointerdown, which gives no user activation', () => {
      stop = mod.initDisplayStatus();
      document.dispatchEvent(new Event('pointerdown'));
      expect(parse(mod.buildDisplayStatus()).gesture_age).toBe('none');
    });

    it('stops counting gestures after stop()', () => {
      stop = mod.initDisplayStatus();
      stop();
      stop = undefined;
      document.dispatchEvent(new Event('pointerup'));
      expect(parse(mod.buildDisplayStatus()).gesture_age).toBe('none');
    });

    it('leaves out the keep-awake fields when keep-awake is off', () => {
      stop = mod.initDisplayStatus({ keepAwake: false });
      const keys = Object.keys(parse(mod.buildDisplayStatus()));
      expect(keys).toEqual([
        'secure_context',
        'fullscreen',
        'standalone',
        'visibility',
        'gesture_age',
      ]);
      mod.KEEP_AWAKE_FIELDS.forEach((field) =>
        expect(keys).not.toContain(field),
      );
    });

    it('sends the keep-awake fields again after stop()', () => {
      stop = mod.initDisplayStatus({ keepAwake: false });
      stop();
      stop = undefined;
      expect(parse(mod.buildDisplayStatus())).toHaveProperty('lock');
    });
  });

  describe('the contract shared with the server', () => {
    // The server test reads the same file, so a field or value added on
    // one side only fails one of the two suites.
    const contract = JSON.parse(
      readFileSync(
        resolve(__dirname, '../fixtures/display_status.json'),
        'utf8',
      ),
    );

    it('builds exactly the fields the server allows, in its order', () => {
      expect(Object.keys(parse(mod.buildDisplayStatus()))).toEqual(
        contract.fields,
      );
    });

    it('builds the iPad line the server test parses', () => {
      keepAwake = {
        lock: 'none',
        video: 'playing',
        videoProgress: 'advancing',
        videoMuted: false,
        videoLoop: 'manual',
        videoVisible: true,
        videoPipExits: 0,
      };
      setProperty(document, 'fullscreenElement', document.documentElement);
      stop = mod.initDisplayStatus();
      document.dispatchEvent(new Event('pointerup'));
      vi.advanceTimersByTime(42_000);

      expect(mod.buildDisplayStatus()).toBe(contract.ipad_playing);
    });

    it('caps counts at the largest values the server accepts', () => {
      setProperty(window, 'isSecureContext', true);
      setProperty(navigator, 'wakeLock', { request: vi.fn() });
      setProperty(document, 'visibilityState', 'hidden');
      setProperty(window, 'matchMedia', (query) => ({
        matches: query === '(display-mode: minimal-ui)',
      }));
      keepAwake = {
        lock: 'refused:NotAllowedError',
        video: 'blocked:NotAllowedError',
        videoProgress: 'stalled',
        videoMuted: true,
        videoLoop: 'manual',
        videoVisible: false,
        videoPipExits: 1e12,
      };
      stop = mod.initDisplayStatus();
      document.dispatchEvent(new Event('keydown'));
      // 200 days without a tap: past seven digits of seconds.
      vi.advanceTimersByTime(200 * 24 * 60 * 60 * 1000);

      expect(mod.buildDisplayStatus()).toBe(contract.largest_values);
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
        videoProgress: 'stalled',
        videoMuted: true,
        videoLoop: 'manual',
        videoVisible: false,
        videoPipExits: 9999999,
      };
      const value = mod.displayStatusHeaders(`${window.location.origin}/x`)[
        'X-Smplfrm-Display'
      ];
      expect(value.length).toBeLessThan(512);
      expect(value).toMatch(/^[\x21-\x7e]+$/);
    });
  });
});
