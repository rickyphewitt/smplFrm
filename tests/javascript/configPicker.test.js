/**
 * Config picker: which config the settings window edits.
 *
 * The window opens on the config this frame shows (data-config-id) and lists
 * every config in a picker. Picking one only changes which config the
 * Display, Images, Plugins and Filters tabs read and save. It links nothing:
 * no frame group and no active flag changes, and the frame keeps its config.
 *
 * Uses the real template markup and a small in-memory fake of the configs
 * and plugins API, and checks both the form and the requests sent.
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
const PAGE_SIZE = 5;

const FRAME = 'cfgframe00000001';
const OTHER = 'cfgother00000002';
const PRESET = 'cfgpreset0000003';

function loadTemplateHtml() {
  const raw = readFileSync(TEMPLATE_PATH, 'utf-8')
    .replace(/\{%.*?%\}/g, '')
    .replace(/\{\{.*?\}\}/g, '');
  return raw.replace(/<script[\s\S]*?<\/script>/g, '');
}

function makeConfig(id, name, overrides = {}) {
  return {
    id,
    attributes: {
      name,
      description: '',
      is_active: false,
      display_date: false,
      display_clock: false,
      image_refresh_interval: 30,
      image_transition_interval: 1000,
      image_zoom_effect: false,
      image_transition_type: 'fade',
      image_cache_timeout: 300,
      image_fill_mode: 'contain',
      force_date_from_path: false,
      timezone: 'UTC',
      plugins: [],
      theme: 'gallery',
      library_filter_enabled: false,
      ...overrides,
    },
    filterId: null,
  };
}

function createFakeApi() {
  const state = {
    configs: [
      makeConfig(FRAME, 'custom-frame', { display_clock: true }),
      makeConfig(OTHER, 'custom-other', {
        is_active: true,
        plugins: ['spotify'],
      }),
      makeConfig(PRESET, 'smplFrm Minimal'),
      makeConfig('cfgextra00000004', 'custom-4'),
      makeConfig('cfgextra00000005', 'custom-5'),
      makeConfig('cfgextra00000006', 'custom-6'),
    ],
    calls: [],
    holds: [],
    nextCopy: 1,
  };

  const resource = (c) => ({
    type: 'configs',
    id: c.id,
    attributes: { ...c.attributes },
    relationships: {
      library_filter: {
        data: c.filterId ? { type: 'library_filters', id: c.filterId } : null,
      },
    },
  });

  const page = (items, n, toResource) => {
    const pages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
    return {
      data: items.slice((n - 1) * PAGE_SIZE, n * PAGE_SIZE).map(toResource),
      links: { prev: n > 1 ? 'prev' : null, next: n < pages ? 'next' : null },
      meta: { pagination: { page: n, pages, count: items.length } },
    };
  };

  function handle(method, path, params, body) {
    const [type, id] = path.split('/');
    const n = Number(params.get('page[number]') || 1);
    if (type === 'configs') {
      if (method === 'GET' && !id) {
        if (state.failList) {
          return {
            status: 500,
            body: { errors: [{ status: '500', detail: 'Down' }] },
          };
        }
        return { status: 200, body: page(state.configs, n, resource) };
      }
      if (method === 'DELETE') {
        state.configs = state.configs.filter((c) => c.id !== id);
        return { status: 204, body: null };
      }
      if (method === 'POST') {
        const sourceId = body.data.relationships.source_config.data.id;
        const source = state.configs.find((c) => c.id === sourceId);
        const copy = makeConfig(
          `cfgcopy${String(state.nextCopy++).padStart(9, '0')}`,
          `custom-copy-${state.nextCopy}`,
          { ...body.data.attributes, is_active: source.attributes.is_active },
        );
        state.configs.push(copy);
        return { status: 201, body: { data: resource(copy) } };
      }
      const config = state.configs.find((c) => c.id === id);
      if (!config) {
        return {
          status: 403,
          body: { errors: [{ status: '403', detail: 'Access denied' }] },
        };
      }
      if (method === 'GET') {
        return { status: 200, body: { data: resource(config) } };
      }
      if (method === 'PUT') {
        const { is_active, ...attrs } = body.data.attributes;
        Object.assign(config.attributes, attrs);
        config.filterId =
          body.data.relationships?.library_filter?.data?.id ?? null;
        return { status: 200, body: { data: resource(config) } };
      }
    }
    if (type === 'plugins') {
      return {
        status: 200,
        body: page([{ id: 'plugin0000000001', name: 'spotify' }], 1, (p) => ({
          type: 'plugins',
          id: p.id,
          attributes: { name: p.name, description: '' },
        })),
      };
    }
    if (type === 'library_filters' || type === 'images' || type === 'themes') {
      return { status: 200, body: page([], 1, (x) => x) };
    }
    return { status: 200, body: { data: null } };
  }

  async function fetchImpl(url, options = {}) {
    const method = (options.method || 'GET').toUpperCase();
    const parsed = new URL(url);
    const path = parsed.pathname.replace(/^\/api\/v1\//, '');
    const body = options.body ? JSON.parse(options.body) : undefined;
    state.calls.push({ method, path, body });
    const result = handle(method, path, parsed.searchParams, body);
    // A held read answers only when the test releases it, so tests can
    // make answers arrive late or out of order.
    const holdIndex = state.holds.findIndex(
      (h) => h.method === method && h.path === path,
    );
    if (holdIndex >= 0) {
      const [hold] = state.holds.splice(holdIndex, 1);
      await hold.gate;
    }
    return {
      ok: result.status >= 200 && result.status < 300,
      status: result.status,
      headers: new Headers({ 'Content-Type': 'application/vnd.api+json' }),
      json: () => Promise.resolve(result.body),
    };
  }

  const writes = () => state.calls.filter((c) => c.method !== 'GET');
  const config = (id) => state.configs.find((c) => c.id === id);
  /** Holds the next matching request; returns the function that frees it. */
  const hold = (method, path) => {
    let release;
    const gate = new Promise((resolve) => (release = resolve));
    state.holds.push({ method, path, gate });
    return release;
  };
  return { state, fetchImpl, writes, config, hold };
}

describe('config picker', () => {
  let window, document, api, mod;

  const $ = (id) => document.getElementById(id);
  const click = (el) =>
    el.dispatchEvent(new window.Event('click', { bubbles: true }));
  const pick = (id) => {
    $('setting-config-picker').value = id;
    $('setting-config-picker').dispatchEvent(
      new window.Event('change', { bubbles: true }),
    );
  };
  const options = () =>
    Array.from($('setting-config-picker').options).map((o) => o.textContent);

  async function openWindow() {
    click($('logo-icon'));
    await vi.waitFor(() => {
      expect($('setting-config-picker').options.length).toBe(6);
      expect($('settings-modal').dataset.configLoaded).toBe('true');
    });
  }

  async function openTab(name) {
    click(document.querySelector(`.tab-btn[data-tab="${name}"]`));
    await vi.waitFor(() =>
      expect(document.querySelector(`#tab-${name} .spinner`)).toBeNull(),
    );
  }

  beforeEach(async () => {
    vi.resetModules();
    api = createFakeApi();
    global.fetch = vi.fn(api.fetchImpl);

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
    document.getElementById('settings-modal').dataset.configId = FRAME;

    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.spyOn(console, 'log').mockImplementation(() => {});
    vi.spyOn(console, 'debug').mockImplementation(() => {});
    mod = await import(MAIN_PATH);
    mod.init();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.resetModules();
  });

  it("opens on this frame's config and lists every config", async () => {
    await openWindow();

    expect($('setting-config-picker').value).toBe(FRAME);
    expect(options()).toEqual([
      'custom-frame (this frame)',
      'custom-other (default)',
      'smplFrm Minimal',
      'custom-4',
      'custom-5',
      'custom-6',
    ]);
    expect($('setting-clock').checked).toBe(true);
  });

  it("lists this frame's config first and the default second", async () => {
    // The API lists them last, after the others.
    const [frame, other, ...rest] = api.state.configs;
    api.state.configs = [...rest, other, frame];

    await openWindow();

    expect(options().slice(0, 3)).toEqual([
      'custom-frame (this frame)',
      'custom-other (default)',
      'smplFrm Minimal',
    ]);
    expect(options().slice(3)).toEqual(['custom-4', 'custom-5', 'custom-6']);
  });

  it('marks a config that is both this frame and the default once', async () => {
    api.config(OTHER).attributes.is_active = false;
    api.config(FRAME).attributes.is_active = true;

    await openWindow();

    expect(options()[0]).toBe('custom-frame (this frame, default)');
    expect(options().filter((o) => o.includes('('))).toHaveLength(1);
  });

  it('loads the picked config into the form and saves to it only', async () => {
    await openWindow();

    pick(OTHER);
    await vi.waitFor(() => expect($('setting-clock').checked).toBe(false));
    $('setting-date').checked = true;
    click($('save-settings'));

    await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
    const [put] = api.writes();
    expect(put.method).toBe('PUT');
    expect(put.path).toBe(`configs/${OTHER}`);
    expect(api.config(OTHER).attributes.display_date).toBe(true);
    expect(api.config(FRAME).attributes.display_date).toBe(false);
    // Picking linked nothing: the frame still names its own config.
    expect($('settings-modal').dataset.configId).toBe(FRAME);
    expect(api.config(OTHER).attributes.is_active).toBe(true);
    expect(api.config(FRAME).attributes.is_active).toBe(false);
  });

  it('makes no request that links a config when a config is picked', async () => {
    await openWindow();

    pick(OTHER);
    await vi.waitFor(() => expect($('setting-clock').checked).toBe(false));

    expect(api.writes()).toEqual([]);
  });

  it("shows the picked config's plugin toggles", async () => {
    await openWindow();
    await openTab('plugins');
    expect(document.querySelector('.plugin-toggle').checked).toBe(false);

    pick(OTHER);

    await vi.waitFor(() =>
      expect(document.querySelector('.plugin-toggle').checked).toBe(true),
    );
  });

  it('starts again on the frame config each time the window opens', async () => {
    await openWindow();
    pick(OTHER);
    await vi.waitFor(() => expect($('setting-clock').checked).toBe(false));
    click($('close-modal'));

    click($('logo-icon'));

    await vi.waitFor(() => {
      expect($('setting-config-picker').value).toBe(FRAME);
      expect($('setting-clock').checked).toBe(true);
    });
  });

  it('hides on tabs that do not edit one config', async () => {
    await openWindow();
    expect($('config-picker-item').style.display).toBe('');

    for (const tab of ['presets', 'tasks', 'about']) {
      click(document.querySelector(`.tab-btn[data-tab="${tab}"]`));
      expect($('config-picker-item').style.display).toBe('none');
    }
    click(document.querySelector('.tab-btn[data-tab="images"]'));
    expect($('config-picker-item').style.display).toBe('');
  });

  it('copies a picked preset without moving this frame to the copy', async () => {
    await openWindow();
    pick(PRESET);
    await vi.waitFor(() =>
      expect($('settings-modal').dataset.configName).toBe('smplFrm Minimal'),
    );

    click($('save-settings'));

    await vi.waitFor(() =>
      expect(api.writes().some((c) => c.method === 'POST')).toBe(true),
    );
    const post = api.writes().find((c) => c.method === 'POST');
    expect(post.body.data.relationships.source_config.data.id).toBe(PRESET);
    expect($('settings-modal').dataset.configId).toBe(FRAME);

    // The form now edits the copy, so a second Save updates it.
    const copyId = post && api.state.configs.at(-1).id;
    await vi.waitFor(() =>
      expect($('setting-config-picker').value).toBe(copyId),
    );
    click($('save-settings'));
    await vi.waitFor(() => expect(api.writes()).toHaveLength(2));
    const second = api.writes()[1];
    expect(second.method).toBe('PUT');
    expect(second.path).toBe(`configs/${copyId}`);
  });

  it('moves this frame to the copy when it showed the preset', async () => {
    $('settings-modal').dataset.configId = PRESET;
    await openWindow();

    click($('save-settings'));

    await vi.waitFor(() =>
      expect($('settings-modal').dataset.configId).toMatch(/^cfgcopy/),
    );
    expect($('settings-modal').dataset.changesSaved).toBe('true');
  });

  describe('a failed config list read', () => {
    const failingFetch = () =>
      vi.fn(() => Promise.reject(new Error('network down')));

    it('does nothing when the page has no picker', async () => {
      $('setting-config-picker').remove();
      global.fetch = failingFetch();

      await expect(mod.loadConfigPicker()).resolves.toBeUndefined();
      expect(global.fetch).not.toHaveBeenCalled();
    });

    it('does not fail when the picker is gone before the read fails', async () => {
      let rejectRead;
      global.fetch = vi.fn(
        () => new Promise((_, reject) => (rejectRead = reject)),
      );

      const loading = mod.loadConfigPicker();
      $('setting-config-picker').remove();
      rejectRead(new Error('network down'));

      await expect(loading).resolves.toBeUndefined();
    });

    it('disables the picker when it is still there', async () => {
      global.fetch = failingFetch();

      await mod.loadConfigPicker();

      expect($('setting-config-picker').disabled).toBe(true);
    });
  });

  describe('settings only the default config sets', () => {
    const fields = ['setting-cache-timeout', 'setting-force-date-path'];

    it('point screen readers at their hint line', () => {
      for (const id of fields) {
        expect($(id).getAttribute('aria-describedby')).toBe(`${id}-hint`);
      }
    });

    it('are greyed out with a tooltip and a hint while another config is edited', async () => {
      // This frame's config is not the default one.
      await openWindow();

      for (const id of fields) {
        expect($(id).disabled).toBe(true);
        expect($(id).parentElement.title).toBe(mod.DEFAULT_ONLY_TITLE);
        expect($(`${id}-hint`).hidden).toBe(false);
        expect($(`${id}-hint`).textContent).toContain(
          'Set by the default config.',
        );
      }
    });

    it("show the default config's values, not the edited config's", async () => {
      api.config(FRAME).attributes.image_cache_timeout = 120;
      api.config(FRAME).attributes.force_date_from_path = false;
      api.config(OTHER).attributes.image_cache_timeout = 900;
      api.config(OTHER).attributes.force_date_from_path = true;

      await openWindow();

      await vi.waitFor(() =>
        expect($('setting-cache-timeout').value).toBe('900'),
      );
      expect($('setting-force-date-path').checked).toBe(true);
    });

    it('switch the picker to the default config from the hint link', async () => {
      await openWindow();

      click(
        $('setting-cache-timeout-hint').querySelector('.edit-default-config'),
      );

      await vi.waitFor(() =>
        expect($('setting-cache-timeout').disabled).toBe(false),
      );
      expect($('setting-config-picker').value).toBe(OTHER);
      expect($('setting-cache-timeout-hint').hidden).toBe(true);
      expect(api.writes()).toEqual([]);
    });

    it('can be changed and saved on the default config', async () => {
      await openWindow();
      pick(OTHER);
      await vi.waitFor(() =>
        expect($('setting-cache-timeout').disabled).toBe(false),
      );
      for (const id of fields) {
        expect($(id).parentElement.hasAttribute('title')).toBe(false);
        expect($(`${id}-hint`).hidden).toBe(true);
      }

      $('setting-cache-timeout').value = '999';
      $('setting-force-date-path').checked = true;
      click($('save-settings'));

      await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
      expect(api.config(OTHER).attributes).toMatchObject({
        image_cache_timeout: 999,
        force_date_from_path: true,
      });
    });

    it("keep the edited config's own values when it is saved", async () => {
      api.config(FRAME).attributes.image_cache_timeout = 120;
      // The form shows the default's values; they must not be written here.
      api.config(OTHER).attributes.image_cache_timeout = 900;
      api.config(OTHER).attributes.force_date_from_path = true;
      await openWindow();
      await vi.waitFor(() =>
        expect($('setting-cache-timeout').value).toBe('900'),
      );
      $('setting-date').checked = true;

      click($('save-settings'));

      await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
      const [put] = api.writes();
      expect(put.path).toBe(`configs/${FRAME}`);
      expect(put.body.data.attributes).toMatchObject({
        image_cache_timeout: 120,
        force_date_from_path: false,
        display_date: true,
      });
    });
  });

  describe('two loads in a row', () => {
    beforeEach(() => {
      api.config(OTHER).attributes.image_refresh_interval = 55;
      api.config(PRESET).attributes.image_refresh_interval = 77;
    });

    it('keeps the form on the last pick when answers arrive out of order', async () => {
      await openWindow();
      const releaseOther = api.hold('GET', `configs/${OTHER}`);
      const releasePreset = api.hold('GET', `configs/${PRESET}`);

      pick(OTHER);
      pick(PRESET);
      releasePreset();
      await vi.waitFor(() => expect($('setting-refresh').value).toBe('77'));
      releaseOther();
      // Let the late answer for the first pick arrive.
      await new Promise((resolve) => setTimeout(resolve, 20));

      expect($('setting-config-picker').value).toBe(PRESET);
      expect($('setting-refresh').value).toBe('77');
      expect($('settings-modal').dataset.configName).toBe('smplFrm Minimal');
    });

    it('blocks Save and the picker while a pick loads', async () => {
      await openWindow();
      const release = api.hold('GET', `configs/${OTHER}`);

      pick(OTHER);
      await vi.waitFor(() => expect($('save-settings').disabled).toBe(true));
      expect($('setting-config-picker').disabled).toBe(true);
      expect($('settings-modal').dataset.configLoaded).toBe('false');
      click($('save-settings'));
      await new Promise((resolve) => setTimeout(resolve, 20));
      expect(api.writes()).toEqual([]);

      release();
      await vi.waitFor(() => expect($('save-settings').disabled).toBe(false));
      expect($('setting-config-picker').disabled).toBe(false);
      expect($('setting-refresh').value).toBe('55');
    });
  });

  describe('after the Presets tab changes configs', () => {
    const DELETABLE = 'cfgextra00000004';

    async function deleteOnPresets(id) {
      await openTab('presets');
      await vi.waitFor(() =>
        expect(
          document.querySelector(`.preset-delete-btn[data-id="${id}"]`),
        ).not.toBeNull(),
      );
      click(document.querySelector(`.preset-delete-btn[data-id="${id}"]`));
      await vi.waitFor(() => expect(api.config(id)).toBeUndefined());
    }

    it('drops a deleted config from the picker', async () => {
      await openWindow();

      await deleteOnPresets(DELETABLE);
      await openTab('display');

      await vi.waitFor(() => expect(options()).not.toContain('custom-4'));
      expect(options()).toHaveLength(5);
    });

    it("goes back to this frame's config when the picked one is deleted", async () => {
      await openWindow();
      pick(DELETABLE);
      await vi.waitFor(() =>
        expect($('settings-modal').dataset.configName).toBe('custom-4'),
      );

      await deleteOnPresets(DELETABLE);

      await vi.waitFor(() =>
        expect($('setting-config-picker').value).toBe(FRAME),
      );
      await vi.waitFor(() =>
        expect($('settings-modal').dataset.configName).toBe('custom-frame'),
      );
      expect($('save-settings').disabled).toBe(false);
    });

    it('shows a renamed config under its new name', async () => {
      await openWindow();
      await openTab('presets');
      api.config(DELETABLE).attributes.name = 'renamed elsewhere';

      await openTab('images');

      await vi.waitFor(() => expect(options()).toContain('renamed elsewhere'));
    });
  });

  describe('when the default config cannot be read', () => {
    it('shows the two fields empty and says the default is unavailable', async () => {
      api.config(FRAME).attributes.image_cache_timeout = 120;
      api.config(FRAME).attributes.force_date_from_path = true;
      // The picker list loads; the later default lookup fails.
      click($('logo-icon'));
      await vi.waitFor(() =>
        expect($('setting-config-picker').options.length).toBe(6),
      );
      api.state.failList = true;
      pick(PRESET);
      pick(FRAME);

      await vi.waitFor(() =>
        expect($('settings-modal').dataset.configLoaded).toBe('true'),
      );
      expect($('setting-cache-timeout').value).toBe('');
      expect($('setting-force-date-path').checked).toBe(false);
      for (const id of ['setting-cache-timeout', 'setting-force-date-path']) {
        const hint = $(`${id}-hint`);
        expect(hint.hidden).toBe(false);
        expect(hint.querySelector('.setting-hint-unavailable').hidden).toBe(
          false,
        );
        expect(hint.textContent).toContain('(default config unavailable)');
      }
    });

    it('hides the unavailable note when the default is read', async () => {
      await openWindow();

      expect(
        $('setting-cache-timeout-hint').querySelector(
          '.setting-hint-unavailable',
        ).hidden,
      ).toBe(true);
    });
  });
});
