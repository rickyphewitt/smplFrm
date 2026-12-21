/**
 * Settings window navigation: the tab list is grouped under three headings,
 * Groups is a tab of its own, the active entry is marked for screen readers,
 * and on a small screen the list sits behind one menu button.
 *
 * Uses the real template markup, so the test reads the same buttons and
 * headings the page ships. Opening the menu and picking a row are behaviour
 * of main.js; how the list looks at each width is CSS and is not covered here.
 */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { JSDOM } from 'jsdom';
import { readFileSync } from 'fs';
import { resolve } from 'path';

const TEMPLATE_PATH = resolve(
  __dirname,
  '../../src/smplfrm/smplfrm/templates/index.html',
);
const MAIN_PATH = '../../src/smplfrm/smplfrm/static/main.js';

const GROUPS = [
  ['Frame', ['display', 'images', 'library', 'filters', 'plugins']],
  ['All frames', ['frames', 'groups', 'presets']],
  ['System', ['tasks', 'about']],
];

function loadTemplateHtml() {
  const raw = readFileSync(TEMPLATE_PATH, 'utf-8')
    .replace(/\{%.*?%\}/g, '')
    .replace(/\{\{.*?\}\}/g, '');
  return raw.replace(/<script[\s\S]*?<\/script>/g, '');
}

describe('settings window navigation', () => {
  let window, document;

  const $ = (id) => document.getElementById(id);
  const tab = (name) => document.querySelector(`.tab-btn[data-tab="${name}"]`);
  const click = (el) =>
    el.dispatchEvent(new window.Event('click', { bubbles: true }));
  const settle = () => new Promise((r) => setTimeout(r, 0));

  async function openWindow() {
    click($('logo-icon'));
    await vi.waitFor(() =>
      expect(document.querySelector('.spinner')).toBeNull(),
    );
  }

  function closeWindow() {
    document.dispatchEvent(
      new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }),
    );
  }

  beforeEach(async () => {
    vi.resetModules();
    global.fetch = vi.fn(() =>
      Promise.resolve({
        ok: true,
        status: 200,
        headers: new Headers({ 'Content-Type': 'application/vnd.api+json' }),
        json: () => Promise.resolve({ data: null }),
      }),
    );
    const dom = new JSDOM(loadTemplateHtml(), { url: 'http://localhost' });
    window = dom.window;
    document = window.document;
    global.window = window;
    vi.stubGlobal('document', document);
    global.Image = window.Image;
    global.Headers = window.Headers;
    window.SMPL_CONFIG = {
      transitionInterval: 1000,
      refreshInterval: 3000,
      host: 'http://localhost',
      port: '8321',
      displayDate: false,
      displayClock: false,
      imageZoomEffect: false,
      imageTransitionType: 'fade',
      plugins: [],
    };
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.spyOn(console, 'log').mockImplementation(() => {});
    vi.spyOn(console, 'debug').mockImplementation(() => {});
    const mod = await import(MAIN_PATH);
    mod.init();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.resetModules();
  });

  describe('the grouped list', () => {
    it('has three headed groups holding the tabs in order', () => {
      const groups = Array.from(document.querySelectorAll('.tab-group'));
      expect(
        groups.map((g) => [
          g.querySelector('.tab-group-heading').textContent,
          Array.from(g.querySelectorAll('.tab-btn')).map((b) => b.dataset.tab),
        ]),
      ).toEqual(GROUPS);
    });

    it('names each group by its heading for screen readers', () => {
      document.querySelectorAll('.tab-group').forEach((group) => {
        expect(group.getAttribute('role')).toBe('group');
        const heading = document.getElementById(
          group.getAttribute('aria-labelledby'),
        );
        expect(heading).toBe(group.querySelector('.tab-group-heading'));
      });
    });

    it('lists only buttons, so every tab can be reached with Tab', () => {
      const list = $('tab-menu-list');
      const tabs = Array.from(list.querySelectorAll('[data-tab]'));
      expect(tabs).toHaveLength(10);
      tabs.forEach((el) => expect(el.tagName).toBe('BUTTON'));
    });

    it('gives every tab a panel', () => {
      document.querySelectorAll('.tab-btn').forEach((btn) => {
        expect($(`tab-${btn.dataset.tab}`)).not.toBeNull();
      });
    });

    it('makes Groups a tab of its own, after Frames', () => {
      expect(tab('groups').textContent).toBe('Groups');
      expect(tab('groups').previousElementSibling).toBe(tab('frames'));
      expect($('tab-groups')).not.toBe($('tab-frames'));
    });
  });

  describe('the active entry', () => {
    it('is the only one marked with aria-current', () => {
      const marked = document.querySelectorAll('.tab-btn[aria-current]');
      expect(marked).toHaveLength(1);
      expect(marked[0]).toBe(tab('display'));
    });

    it('moves with the selection', async () => {
      click(tab('about'));
      await settle();
      const marked = document.querySelectorAll('.tab-btn[aria-current]');
      expect(marked).toHaveLength(1);
      expect(marked[0]).toBe(tab('about'));
      expect(tab('display').hasAttribute('aria-current')).toBe(false);
    });

    it('is still the open tab when the window opens again', async () => {
      await openWindow();
      click(tab('about'));
      await settle();
      closeWindow();
      await openWindow();
      expect(tab('about').classList.contains('active')).toBe(true);
      expect(tab('about').getAttribute('aria-current')).toBe('true');
      expect($('tab-about').classList.contains('active')).toBe(true);
    });
  });

  describe('the small-screen menu button', () => {
    it('starts closed and names the group and the open tab', () => {
      const button = $('tab-menu-btn');
      expect(button.tagName).toBe('BUTTON');
      expect(button.getAttribute('aria-expanded')).toBe('false');
      expect(button.getAttribute('aria-controls')).toBe('tab-menu-list');
      expect(button.querySelector('.tab-menu-group').textContent).toBe('Frame');
      expect(button.querySelector('.tab-menu-current').textContent).toBe(
        'Display',
      );
    });

    it('opens and closes the list', () => {
      click($('tab-menu-btn'));
      expect($('tab-menu-btn').getAttribute('aria-expanded')).toBe('true');
      click($('tab-menu-btn'));
      expect($('tab-menu-btn').getAttribute('aria-expanded')).toBe('false');
    });

    it('shows the group and tab of each pick, and closes on the pick', async () => {
      for (const [name, group, label] of [
        ['groups', 'All frames', 'Groups'],
        ['about', 'System', 'About'],
        ['plugins', 'Frame', 'Plugins'],
      ]) {
        click($('tab-menu-btn'));
        click(tab(name));
        await settle();
        const button = $('tab-menu-btn');
        expect(button.getAttribute('aria-expanded')).toBe('false');
        expect(button.querySelector('.tab-menu-group').textContent).toBe(group);
        expect(button.querySelector('.tab-menu-current').textContent).toBe(
          label,
        );
      }
    });

    it('puts focus on the button when a pick closes the list', async () => {
      click($('tab-menu-btn'));
      tab('images').focus();
      click(tab('images'));
      await settle();
      expect(document.activeElement).toBe($('tab-menu-btn'));
    });

    it('leaves focus alone when a tab is picked from the side list', async () => {
      tab('images').focus();
      click(tab('images'));
      await settle();
      expect(document.activeElement).toBe(tab('images'));
    });

    it('opens collapsed each time the window opens', async () => {
      await openWindow();
      click($('tab-menu-btn'));
      closeWindow();
      await openWindow();
      expect($('tab-menu-btn').getAttribute('aria-expanded')).toBe('false');
    });

    it('keeps switching tabs when the menu button is gone', async () => {
      $('tab-menu-btn').remove();
      click(tab('images'));
      await settle();
      expect(tab('images').classList.contains('active')).toBe(true);
    });
  });
});
