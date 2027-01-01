/**
 * Frames tab: the frame list, the frame edit form, and the Groups view.
 *
 * Uses the real template markup and a small in-memory fake of the frames,
 * frame_statuses, frame_groups and configs API, and checks both what the
 * screen shows and the requests it sends.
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

const DEFAULT_CONFIG = 'cfgdefault000001';
const OTHER_CONFIG = 'cfgother00000002';
const NAME_TAKEN = {
  errors: [
    {
      status: '400',
      code: 'frame_name_taken',
      detail: 'Another frame already uses this name.',
    },
  ],
};

function loadTemplateHtml() {
  const raw = readFileSync(TEMPLATE_PATH, 'utf-8')
    .replace(/\{%.*?%\}/g, '')
    .replace(/\{\{.*?\}\}/g, '');
  return raw.replace(/<script[\s\S]*?<\/script>/g, '');
}

function makeFrame(n, overrides = {}) {
  const id = `frame${String(n).padStart(11, '0')}`;
  return {
    id,
    attributes: {
      name: `Frame ${n}`,
      description: '',
      device_type: 'tablet',
      keep_awake: true,
      touch_enabled: true,
      ...overrides.attributes,
    },
    groupId: overrides.groupId ?? null,
    status: {
      health: 'ok',
      last_seen: '2026-12-13T20:41:07Z',
      ...overrides.status,
    },
  };
}

function makeGroup(n, configId = DEFAULT_CONFIG) {
  return {
    id: `group${String(n).padStart(11, '0')}`,
    name: `Group ${n}`,
    configId,
  };
}

function createFakeApi() {
  const state = {
    frames: [
      makeFrame(1, { groupId: 'group00000000001' }),
      makeFrame(2, { status: { health: 'stale' } }),
      makeFrame(3, { status: { health: 'asleep' } }),
      makeFrame(4, { status: { last_seen: null } }),
      makeFrame(5, {
        attributes: {
          device_type: 'phone',
          keep_awake: false,
          touch_enabled: false,
        },
      }),
      makeFrame(6),
    ],
    groups: [1, 2, 3, 4, 5, 6].map((n) => makeGroup(n)),
    configs: [
      { id: OTHER_CONFIG, name: 'custom-other', is_active: false },
      { id: DEFAULT_CONFIG, name: 'smplFrm', is_active: true },
    ],
    calls: [],
    failStatusFor: null,
    failGroups: false,
    // Answers the next matching request with this error, once.
    refusals: [],
    holds: [],
    nextGroup: 7,
  };
  state.groups[1].configId = OTHER_CONFIG;

  const frameResource = (f) => ({
    type: 'frames',
    id: f.id,
    attributes: { ...f.attributes, created: 'then', updated: 'now' },
    relationships: {
      group: {
        data: f.groupId ? { type: 'frame_groups', id: f.groupId } : null,
      },
      status: { data: { type: 'frame_statuses', id: `status-${f.id}` } },
      state: { data: { type: 'frame_states', id: `state-${f.id}` } },
    },
  });
  const groupResource = (g) => ({
    type: 'frame_groups',
    id: g.id,
    attributes: { name: g.name, created: 'then', updated: 'now' },
    relationships: {
      config: { data: { type: 'configs', id: g.configId } },
      frames: {
        data: state.frames
          .filter((f) => f.groupId === g.id)
          .map((f) => ({ type: 'frames', id: f.id })),
      },
    },
  });
  const configResource = (c) => ({
    type: 'configs',
    id: c.id,
    attributes: { name: c.name, description: '', is_active: c.is_active },
    relationships: { library_filter: { data: null } },
  });
  const statusResource = (f) => ({
    type: 'frame_statuses',
    id: `status-${f.id}`,
    attributes: { ...f.status },
    relationships: { frame: { data: { type: 'frames', id: f.id } } },
  });

  const page = (items, n, toResource) => {
    const pages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
    // The real server answers a page past the end with 404, not an empty list.
    if (n > pages) {
      return {
        errors: [{ status: '404', code: 'not_found', detail: 'Invalid page.' }],
      };
    }
    return {
      data: items.slice((n - 1) * PAGE_SIZE, n * PAGE_SIZE).map(toResource),
      links: { prev: n > 1 ? 'prev' : null, next: n < pages ? 'next' : null },
      meta: { pagination: { page: n, pages, count: items.length } },
    };
  };
  const denied = {
    status: 403,
    body: { errors: [{ status: '403', detail: 'Access denied' }] },
  };

  function handle(method, path, params, body) {
    const refusal = state.refusals.findIndex(
      (r) => r.method === method && r.path === path,
    );
    if (refusal >= 0) {
      const [{ status, body: errorBody }] = state.refusals.splice(refusal, 1);
      return { status, body: errorBody };
    }
    const [type, id] = path.split('/');
    const n = Number(params.get('page[number]') || 1);
    if (type === 'frames') {
      if (method === 'GET' && !id) {
        return { status: 200, body: page(state.frames, n, frameResource) };
      }
      const frame = state.frames.find((f) => f.id === id);
      if (!frame) return denied;
      if (method === 'GET') {
        return { status: 200, body: { data: frameResource(frame) } };
      }
      if (method === 'PUT') {
        const taken = state.frames.some(
          (f) => f.id !== id && f.attributes.name === body.data.attributes.name,
        );
        if (taken) return { status: 400, body: NAME_TAKEN };
        frame.attributes = { ...body.data.attributes };
        frame.groupId = body.data.relationships.group.data?.id ?? null;
        return { status: 200, body: { data: frameResource(frame) } };
      }
    }
    if (type === 'frame_statuses') {
      const wanted = params.get('filter[frame]');
      if (state.failStatusFor === wanted) {
        return {
          status: 500,
          body: { errors: [{ status: '500', detail: 'Down' }] },
        };
      }
      return {
        status: 200,
        body: page(
          state.frames.filter((f) => f.id === wanted),
          1,
          statusResource,
        ),
      };
    }
    if (type === 'frame_groups') {
      if (method === 'GET' && !id) {
        if (state.failGroups) {
          return {
            status: 500,
            body: { errors: [{ status: '500', detail: 'Down' }] },
          };
        }
        return { status: 200, body: page(state.groups, n, groupResource) };
      }
      if (method === 'POST') {
        const group = {
          id: `group${String(state.nextGroup++).padStart(11, '0')}`,
          name: body.data.attributes.name,
          configId: body.data.relationships.config.data.id,
        };
        state.groups.push(group);
        return { status: 201, body: { data: groupResource(group) } };
      }
      const group = state.groups.find((g) => g.id === id);
      if (!group) return denied;
      if (method === 'GET') {
        return { status: 200, body: { data: groupResource(group) } };
      }
      if (method === 'PUT') {
        group.name = body.data.attributes.name;
        group.configId = body.data.relationships.config.data.id;
        return { status: 200, body: { data: groupResource(group) } };
      }
      if (method === 'DELETE') {
        state.groups = state.groups.filter((g) => g.id !== id);
        state.frames.forEach((f) => {
          if (f.groupId === id) f.groupId = null;
        });
        return { status: 204, body: null };
      }
    }
    if (type === 'configs' && method === 'GET' && !id) {
      return { status: 200, body: page(state.configs, n, configResource) };
    }
    if (['library_filters', 'images', 'themes', 'plugins'].includes(type)) {
      return { status: 200, body: page([], 1, (x) => x) };
    }
    return { status: 200, body: { data: null } };
  }

  async function fetchImpl(url, options = {}) {
    const method = (options.method || 'GET').toUpperCase();
    const parsed = new URL(url);
    const path = parsed.pathname.replace(/^\/api\/v1\//, '');
    const body = options.body ? JSON.parse(options.body) : undefined;
    state.calls.push({ method, path, query: parsed.search, body });
    const result = handle(method, path, parsed.searchParams, body);
    // An error document carries its own status, as a page past the end does.
    const status = Number(result.body?.errors?.[0]?.status) || result.status;
    // A held request answers only when the test frees it, so a test can make
    // answers arrive late or out of order.
    const holdIndex = state.holds.findIndex(
      (h) =>
        h.method === method &&
        h.path === path &&
        (h.query === undefined || h.query === parsed.search),
    );
    if (holdIndex >= 0) {
      const [hold] = state.holds.splice(holdIndex, 1);
      await hold.gate;
    }
    return {
      ok: status >= 200 && status < 300,
      status,
      headers: new Headers({ 'Content-Type': 'application/vnd.api+json' }),
      json: () => Promise.resolve(result.body),
    };
  }

  /** Makes the next request for this route fail with an error document. */
  const refuseNext = (method, path, status, detail, code) =>
    state.refusals.push({
      method,
      path,
      status,
      body: { errors: [{ status: String(status), code, detail }] },
    });
  /** Holds the next matching request; returns the function that frees it. */
  const hold = (method, path, query) => {
    let release;
    const gate = new Promise((resolve) => (release = resolve));
    state.holds.push({ method, path, query, gate });
    return release;
  };
  const writes = () => state.calls.filter((c) => c.method !== 'GET');
  const reads = (path) =>
    state.calls.filter((c) => c.method === 'GET' && c.path === path);
  return { state, fetchImpl, writes, reads, refuseNext, hold };
}

describe('Frames tab', () => {
  let window, document, api, mod;

  const $ = (id) => document.getElementById(id);
  const click = (el) =>
    el.dispatchEvent(new window.Event('click', { bubbles: true }));
  const change = (el, value) => {
    el.value = value;
    el.dispatchEvent(new window.Event('change', { bubbles: true }));
  };
  const rows = (bodyId) => Array.from($(bodyId).querySelectorAll('tr'));
  const cells = (row) =>
    Array.from(row.querySelectorAll('td')).map((c) => c.textContent.trim());

  async function openFramesTab() {
    click(document.querySelector('.tab-btn[data-tab="frames"]'));
    await vi.waitFor(() => {
      expect(document.querySelector('#tab-frames .spinner')).toBeNull();
      expect(rows('frame-list-body').length).toBeGreaterThan(0);
    });
  }

  async function openGroups() {
    click(document.querySelector('.tab-btn[data-tab="groups"]'));
    await vi.waitFor(() => {
      expect(document.querySelector('#tab-groups .spinner')).toBeNull();
      expect(rows('group-list-body').length).toBeGreaterThan(0);
    });
  }

  async function openFrame(rowIndex) {
    await openFramesTab();
    click(rows('frame-list-body')[rowIndex].querySelector('.frame-edit-btn'));
    await vi.waitFor(() => expect($('frame-name').value).not.toBe(''));
  }

  async function openGroup(rowIndex) {
    await openGroups();
    click(rows('group-list-body')[rowIndex].querySelector('.group-edit-btn'));
    await vi.waitFor(() => expect($('group-name').value).not.toBe(''));
  }

  const visible = (id) => $(id).style.display !== 'none';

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
    $('settings-modal').dataset.configId = DEFAULT_CONFIG;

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

  describe('the tab', () => {
    it('sits before Groups and hides the config picker', async () => {
      const tabs = Array.from(document.querySelectorAll('.tab-btn')).map(
        (b) => b.dataset.tab,
      );
      expect(tabs.indexOf('groups')).toBe(tabs.indexOf('frames') + 1);
      await openFramesTab();
      expect($('config-picker-item').style.display).toBe('none');
    });

    it('offers each device type the edit form can fill flags for', () => {
      const offered = Array.from($('frame-device-type').options).map(
        (o) => o.value,
      );
      expect(offered).toEqual(Object.keys(mod.FRAME_FLAG_DEFAULTS));
    });
  });

  describe('the frame list', () => {
    it('shows name, group, health and last seen, and no state column', async () => {
      await openFramesTab();
      const headers = Array.from(
        document.querySelectorAll('#frame-list-view th'),
      ).map((th) => th.textContent);
      expect(headers).toEqual([
        'Name',
        'Group',
        'Health',
        'Last seen',
        'Actions',
      ]);
      const first = cells(rows('frame-list-body')[0]);
      expect(first.slice(0, 4)).toEqual([
        'Frame 1',
        'Group 1',
        'OK',
        new Date('2026-12-13T20:41:07Z').toLocaleString(),
      ]);
    });

    it('says None for a frame with no group', async () => {
      await openFramesTab();
      expect(cells(rows('frame-list-body')[1])[1]).toBe('None');
    });

    it('words each health value and marks it with its class', async () => {
      await openFramesTab();
      const marks = rows('frame-list-body')
        .slice(0, 3)
        .map((r) => r.querySelector('.frame-health'));
      expect(marks.map((m) => m.textContent)).toEqual([
        'OK',
        'Stale',
        'Asleep',
      ]);
      expect(marks.map((m) => m.className)).toEqual([
        'frame-health frame-health-ok',
        'frame-health frame-health-stale',
        'frame-health frame-health-asleep',
      ]);
    });

    it('says Never for a frame with no last seen time', async () => {
      await openFramesTab();
      expect(cells(rows('frame-list-body')[3])[3]).toBe('Never');
    });

    it('reads one page of frames and one status per row, and no more', async () => {
      await openFramesTab();
      const frameReads = api.reads('frames');
      expect(frameReads).toHaveLength(1);
      expect(frameReads[0].query).toBe('?page[number]=1');
      const statusReads = api.reads('frame_statuses');
      expect(statusReads.map((c) => c.query)).toEqual(
        api.state.frames
          .slice(0, PAGE_SIZE)
          .map((f) => `?filter[frame]=${f.id}`),
      );
      const asked = api.state.calls.map((c) => `${c.path}${c.query}`).join(' ');
      expect(asked).not.toContain('include');
      expect(asked).not.toContain('frame_states');
    });

    it('shows a dash for a frame whose status cannot be read', async () => {
      api.state.failStatusFor = api.state.frames[1].id;
      await openFramesTab();
      const row = cells(rows('frame-list-body')[1]);
      expect(row.slice(2, 4)).toEqual(['\u2014', '\u2014']);
      // The other rows still show theirs.
      expect(cells(rows('frame-list-body')[0])[2]).toBe('OK');
    });

    it('says Unknown group when the group names cannot be read', async () => {
      api.state.failGroups = true;
      await openFramesTab();
      expect(cells(rows('frame-list-body')[0])[1]).toBe('Unknown group');
      expect(cells(rows('frame-list-body')[1])[1]).toBe('None');
    });

    it('pages with Next and Prev', async () => {
      await openFramesTab();
      expect($('frame-page-info').textContent).toBe('Page 1 of 2');
      expect($('frame-page-prev').disabled).toBe(true);
      click($('frame-page-next'));
      await vi.waitFor(() =>
        expect($('frame-page-info').textContent).toBe('Page 2 of 2'),
      );
      expect(rows('frame-list-body')).toHaveLength(1);
      expect($('frame-page-next').disabled).toBe(true);
      click($('frame-page-prev'));
      await vi.waitFor(() =>
        expect($('frame-page-info').textContent).toBe('Page 1 of 2'),
      );
      expect(rows('frame-list-body')).toHaveLength(5);
    });

    it('shows a placeholder when the frames cannot be read', async () => {
      api.refuseNext('GET', 'frames', 500, 'Down');
      click(document.querySelector('.tab-btn[data-tab="frames"]'));
      await vi.waitFor(() =>
        expect($('frame-list-body').textContent).toContain(
          'Failed to load frames',
        ),
      );
    });

    it('puts a frame name in as text, never as markup', async () => {
      api.state.frames[0].attributes.name = '<img src=x onerror=alert(1)>';
      await openFramesTab();
      const cell = rows('frame-list-body')[0].querySelector('td');
      expect(cell.querySelector('img')).toBeNull();
      expect(cell.textContent).toBe('<img src=x onerror=alert(1)>');
    });
  });

  describe('editing a frame', () => {
    it('opens a form with the frame and every group to choose from', async () => {
      await openFrame(0);
      expect($('frame-detail-title').textContent).toBe('Frame 1');
      expect($('frame-name').value).toBe('Frame 1');
      expect($('frame-device-type').value).toBe('tablet');
      expect($('frame-keep-awake').checked).toBe(true);
      expect($('frame-touch-enabled').checked).toBe(true);
      const options = Array.from($('frame-group').options);
      // The groups span two pages; none is cut off.
      expect(options.map((o) => o.textContent)).toEqual([
        'None (shows the default config)',
        'Group 1',
        'Group 2',
        'Group 3',
        'Group 4',
        'Group 5',
        'Group 6',
      ]);
      expect($('frame-group').value).toBe('group00000000001');
    });

    it('swaps the list bar for Save and Back, and back again', async () => {
      await openFrame(0);
      expect(visible('frames-detail-actions')).toBe(true);
      expect(visible('main-actions')).toBe(false);
      expect(visible('frames-view-switch')).toBe(false);
      click($('frames-detail-back'));
      await vi.waitFor(() => expect(visible('frame-list-view')).toBe(true));
      expect(visible('frames-detail-actions')).toBe(false);
      expect(visible('main-actions')).toBe(true);
    });

    it('keeps the flags it read when it opens, whatever the device type', async () => {
      await openFrame(4);
      expect($('frame-device-type').value).toBe('phone');
      expect($('frame-keep-awake').checked).toBe(false);
      expect($('frame-touch-enabled').checked).toBe(false);
    });

    it('fills in the flags of a device type when one is picked', async () => {
      await openFrame(0);
      change($('frame-device-type'), 'tv');
      expect($('frame-keep-awake').checked).toBe(true);
      expect($('frame-touch-enabled').checked).toBe(false);
      change($('frame-device-type'), 'phone');
      expect($('frame-touch-enabled').checked).toBe(true);
    });

    it('lets a flag be changed after a device type filled it in', async () => {
      await openFrame(0);
      change($('frame-device-type'), 'desktop');
      $('frame-keep-awake').checked = false;
      click($('frames-detail-save'));
      await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
      const sent = api.writes()[0].body.data.attributes;
      expect(sent.device_type).toBe('desktop');
      expect(sent.keep_awake).toBe(false);
      expect(sent.touch_enabled).toBe(true);
    });

    it('copies the server flag defaults table', () => {
      expect(mod.FRAME_FLAG_DEFAULTS).toEqual({
        phone: { keepAwake: true, touchEnabled: true },
        tablet: { keepAwake: true, touchEnabled: true },
        desktop: { keepAwake: true, touchEnabled: true },
        tv: { keepAwake: true, touchEnabled: false },
        unknown: { keepAwake: true, touchEnabled: true },
      });
    });

    it('saves every field with a complete PUT, group included', async () => {
      await openFrame(1);
      $('frame-name').value = '  Kitchen  ';
      $('frame-description').value = 'By the window';
      change($('frame-group'), 'group00000000003');
      click($('frames-detail-save'));
      await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
      const write = api.writes()[0];
      expect(write.method).toBe('PUT');
      expect(write.path).toBe(`frames/${api.state.frames[1].id}`);
      expect(write.body.data.id).toBe(api.state.frames[1].id);
      expect(write.body.data.attributes).toEqual({
        name: 'Kitchen',
        description: 'By the window',
        device_type: 'tablet',
        keep_awake: true,
        touch_enabled: true,
      });
      expect(write.body.data.relationships).toEqual({
        group: { data: { type: 'frame_groups', id: 'group00000000003' } },
      });
      expect(api.state.frames[1].groupId).toBe('group00000000003');
    });

    it('sends a null group for None', async () => {
      await openFrame(0);
      change($('frame-group'), '');
      click($('frames-detail-save'));
      await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
      expect(api.writes()[0].body.data.relationships).toEqual({
        group: { data: null },
      });
    });

    it('keeps a group the list did not return, so Save does not ungroup the frame', async () => {
      api.state.frames[0].groupId = 'groupmissing0001';
      await openFrame(0);
      const select = $('frame-group');
      expect(select.value).toBe('groupmissing0001');
      const kept = select.selectedOptions[0];
      expect(kept.textContent).toBe('Unknown group');
      expect(kept.disabled).toBe(true);
      $('frame-description').value = 'Only the note changed';
      click($('frames-detail-save'));
      await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
      expect(api.writes()[0].body.data.relationships).toEqual({
        group: { data: { type: 'frame_groups', id: 'groupmissing0001' } },
      });
    });

    it('adds no Unknown group option when the group is in the list', async () => {
      await openFrame(0);
      const labels = Array.from($('frame-group').options).map(
        (o) => o.textContent,
      );
      expect(labels).not.toContain('Unknown group');
    });

    it('marks the window as changed, so closing reloads the frame', async () => {
      await openFrame(0);
      click($('frames-detail-save'));
      await vi.waitFor(() =>
        expect($('settings-modal').dataset.changesSaved).toBe('true'),
      );
      expect($('frames-detail-save').textContent).toBe('Saved!');
      expect($('cancel-settings').textContent).toBe('Reload Now');
    });

    it("shows the server's reason and keeps the window unchanged on a refusal", async () => {
      await openFrame(0);
      $('frame-name').value = 'Frame 2';
      click($('frames-detail-save'));
      await vi.waitFor(() =>
        expect($('error-message').textContent).toBe(
          'Another frame already uses this name.',
        ),
      );
      expect($('settings-modal').dataset.changesSaved).not.toBe('true');
    });

    it('shows the saved name in the list afterwards', async () => {
      await openFrame(0);
      $('frame-name').value = 'Hall';
      click($('frames-detail-save'));
      await vi.waitFor(() =>
        expect($('frame-detail-title').textContent).toBe('Hall'),
      );
      click($('frames-detail-back'));
      await vi.waitFor(() =>
        expect(cells(rows('frame-list-body')[0])[0]).toBe('Hall'),
      );
    });

    it('shows a placeholder and blocks Save when the frame cannot be read', async () => {
      await openFramesTab();
      api.refuseNext('GET', `frames/${api.state.frames[0].id}`, 403, 'Denied');
      click(rows('frame-list-body')[0].querySelector('.frame-edit-btn'));
      await vi.waitFor(() =>
        expect($('frame-detail-view').textContent).toContain('Denied'),
      );
      expect($('frames-detail-save').disabled).toBe(true);
      expect($('frame-detail-form').style.display).toBe('none');
    });
  });

  describe('the Groups tab', () => {
    it('is its own tab with its own panel', async () => {
      await openFramesTab();
      expect($('tab-frames').classList.contains('active')).toBe(true);
      click(document.querySelector('.tab-btn[data-tab="groups"]'));
      await vi.waitFor(() => expect(visible('group-list-view')).toBe(true));
      expect($('tab-groups').classList.contains('active')).toBe(true);
      expect($('tab-frames').classList.contains('active')).toBe(false);
      expect($('tab-groups').contains($('group-list-body'))).toBe(true);
      expect($('tab-groups').contains($('group-detail-view'))).toBe(true);
      expect($('tab-frames').contains($('frame-list-body'))).toBe(true);
      expect($('config-picker-item').style.display).toBe('none');
    });

    it('keeps the hidden Frames and Groups buttons working', async () => {
      await openFramesTab();
      expect($('frames-view-switch').hidden).toBe(true);
      click($('frames-view-groups'));
      await vi.waitFor(() => expect(visible('group-list-view')).toBe(true));
      expect($('tab-groups').classList.contains('active')).toBe(true);
      click($('frames-view-frames'));
      await vi.waitFor(() => expect(visible('frame-list-view')).toBe(true));
      expect($('tab-frames').classList.contains('active')).toBe(true);
    });

    it('lists name, config and frame count', async () => {
      await openGroups();
      expect(cells(rows('group-list-body')[0]).slice(0, 3)).toEqual([
        'Group 1',
        'smplFrm (default)',
        '1',
      ]);
      expect(cells(rows('group-list-body')[1]).slice(0, 3)).toEqual([
        'Group 2',
        'custom-other',
        '0',
      ]);
      expect($('group-page-info').textContent).toBe('Page 1 of 2');
    });

    it('says Unknown config when the configs cannot be read', async () => {
      api.state.configs = [];
      await openGroups();
      expect(cells(rows('group-list-body')[0])[1]).toBe('Unknown config');
    });

    it('creates a group on the default config, with a POST', async () => {
      await openGroups();
      click($('group-new'));
      await vi.waitFor(() =>
        expect($('group-detail-title').textContent).toBe('New Group'),
      );
      expect($('group-config').value).toBe(DEFAULT_CONFIG);
      expect(
        Array.from($('group-config').options).map((o) => o.textContent),
      ).toEqual(['custom-other', 'smplFrm (default)']);
      $('group-name').value = ' Upstairs ';
      change($('group-config'), OTHER_CONFIG);
      click($('frames-detail-save'));
      await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
      const write = api.writes()[0];
      expect(write.method).toBe('POST');
      expect(write.path).toBe('frame_groups');
      expect(write.body.data.attributes).toEqual({ name: 'Upstairs' });
      expect(write.body.data.relationships).toEqual({
        config: { data: { type: 'configs', id: OTHER_CONFIG } },
      });
      expect(write.body.data.id).toBeUndefined();
      await vi.waitFor(() =>
        expect($('group-detail-title').textContent).toBe('Upstairs'),
      );
      expect($('settings-modal').dataset.changesSaved).toBe('true');
    });

    it('saves a second edit of a new group as a PUT, not another POST', async () => {
      await openGroups();
      click($('group-new'));
      await vi.waitFor(() =>
        expect($('group-detail-title').textContent).toBe('New Group'),
      );
      $('group-name').value = 'Upstairs';
      click($('frames-detail-save'));
      await vi.waitFor(() =>
        expect($('group-detail-title').textContent).toBe('Upstairs'),
      );
      $('group-name').value = 'Attic';
      click($('frames-detail-save'));
      await vi.waitFor(() => expect(api.writes()).toHaveLength(2));
      expect(api.writes()[1].method).toBe('PUT');
      expect(api.writes()[1].path).toBe(
        `frame_groups/${api.state.groups.at(-1).id}`,
      );
    });

    it('renames a group and sets its config with a complete PUT', async () => {
      await openGroup(0);
      expect($('group-name').value).toBe('Group 1');
      expect($('group-config').value).toBe(DEFAULT_CONFIG);
      $('group-name').value = 'Downstairs';
      change($('group-config'), OTHER_CONFIG);
      click($('frames-detail-save'));
      await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
      const write = api.writes()[0];
      expect(write.method).toBe('PUT');
      expect(write.path).toBe('frame_groups/group00000000001');
      expect(write.body.data.id).toBe('group00000000001');
      expect(write.body.data.attributes).toEqual({ name: 'Downstairs' });
      expect(write.body.data.relationships).toEqual({
        config: { data: { type: 'configs', id: OTHER_CONFIG } },
      });
    });

    it('never writes group membership from the group form', async () => {
      await openGroup(0);
      click($('frames-detail-save'));
      await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
      expect(
        Object.keys(api.writes()[0].body.data.relationships),
      ).not.toContain('frames');
      expect(api.writes().every((w) => w.path.startsWith('frame_groups'))).toBe(
        true,
      );
    });

    it('says how many frames a group has and where to change that', async () => {
      await openGroup(0);
      expect($('group-frames-note').textContent).toContain('1 frame is');
      expect($('group-frames-note').textContent).toContain('Group field');
      click($('frames-detail-back'));
      await vi.waitFor(() => expect(visible('group-list-view')).toBe(true));
      click(rows('group-list-body')[1].querySelector('.group-edit-btn'));
      await vi.waitFor(() => expect($('group-name').value).toBe('Group 2'));
      expect($('group-frames-note').textContent).toContain('0 frames are');
    });

    it('shows the server reason when a group name is taken', async () => {
      await openGroups();
      click($('group-new'));
      await vi.waitFor(() =>
        expect($('group-detail-title').textContent).toBe('New Group'),
      );
      api.refuseNext(
        'POST',
        'frame_groups',
        400,
        'Name taken.',
        'frame_group_name_taken',
      );
      $('group-name').value = 'Group 1';
      click($('frames-detail-save'));
      await vi.waitFor(() =>
        expect($('error-message').textContent).toBe('Name taken.'),
      );
      expect($('settings-modal').dataset.changesSaved).not.toBe('true');
    });

    it('blocks Save when the configs cannot be read', async () => {
      await openGroups();
      api.refuseNext('GET', 'configs', 500, 'Down');
      click($('group-new'));
      await vi.waitFor(() =>
        expect($('frames-detail-save').disabled).toBe(true),
      );
      expect($('group-detail-form').style.display).toBe('none');
    });
  });

  describe('deleting a group', () => {
    const deleteButton = (index) =>
      rows('group-list-body')[index].querySelector('.group-delete-btn');

    it('asks first and says its frames move to the default config', async () => {
      await openGroups();
      click(deleteButton(0));
      expect($('group-delete-confirm').hidden).toBe(false);
      expect($('group-delete-confirm-text').textContent).toBe(
        'Delete the group Group 1? Its frames move to the default config.',
      );
      expect(api.writes()).toHaveLength(0);
      // The safe answer has focus.
      expect(document.activeElement).toBe($('group-delete-confirm-no'));
    });

    it('sends nothing when the owner keeps the group', async () => {
      await openGroups();
      const trigger = deleteButton(0);
      click(trigger);
      click($('group-delete-confirm-no'));
      expect($('group-delete-confirm').hidden).toBe(true);
      expect(api.writes()).toHaveLength(0);
      expect(document.activeElement).toBe(trigger);
      expect(rows('group-list-body')).toHaveLength(5);
    });

    it('deletes the group it asked about once the owner agrees', async () => {
      await openGroups();
      click(deleteButton(1));
      click($('group-delete-confirm-yes'));
      await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
      expect(api.writes()[0].method).toBe('DELETE');
      expect(api.writes()[0].path).toBe('frame_groups/group00000000002');
      await vi.waitFor(() =>
        expect(cells(rows('group-list-body')[1])[0]).toBe('Group 3'),
      );
      expect($('group-delete-confirm').hidden).toBe(true);
      expect($('settings-modal').dataset.changesSaved).toBe('true');
    });

    it('leaves its frames in place and ungrouped', async () => {
      await openGroups();
      click(deleteButton(0));
      click($('group-delete-confirm-yes'));
      await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
      // The one write is the group delete: no frame is written or removed.
      expect(api.writes().every((w) => w.path.startsWith('frame_groups'))).toBe(
        true,
      );
      expect(api.state.frames).toHaveLength(6);
      click(document.querySelector('.tab-btn[data-tab="frames"]'));
      await vi.waitFor(() =>
        expect(cells(rows('frame-list-body')[0])[1]).toBe('None'),
      );
    });

    it('does not delete a second group on a repeated Delete click', async () => {
      await openGroups();
      click(deleteButton(0));
      click($('group-delete-confirm-yes'));
      click($('group-delete-confirm-yes'));
      await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
    });

    it('shows the failure and keeps the list when the delete fails', async () => {
      await openGroups();
      click(deleteButton(0));
      api.refuseNext('DELETE', 'frame_groups/group00000000001', 500, 'Down');
      click($('group-delete-confirm-yes'));
      await vi.waitFor(() =>
        expect(document.getElementById('app-toast').textContent).toBe(
          'Failed to delete the group.',
        ),
      );
      expect(rows('group-list-body')).toHaveLength(5);
      expect($('settings-modal').dataset.changesSaved).not.toBe('true');
    });

    it('goes to the page before when the last group of the last page is deleted', async () => {
      api.state.groups = api.state.groups.slice(0, 6);
      await openGroups();
      click($('group-page-next'));
      await vi.waitFor(() =>
        expect($('group-page-info').textContent).toBe('Page 2 of 2'),
      );
      click(deleteButton(0));
      click($('group-delete-confirm-yes'));
      await vi.waitFor(() =>
        expect($('group-page-info').textContent).toBe('Page 1 of 1'),
      );
      expect(rows('group-list-body')).toHaveLength(5);
      // The server refused the page past the end; that is not shown as a failure.
      expect(
        api.reads('frame_groups').some((c) => c.query === '?page[number]=2'),
      ).toBe(true);
      expect($('group-list-body').querySelector('.ui-error-placeholder')).toBe(
        null,
      );
      expect($('group-page-prev').disabled).toBe(true);
      expect($('group-page-next').disabled).toBe(true);
    });

    it('shows an error when the first page of groups is refused', async () => {
      await openFramesTab();
      api.refuseNext('GET', 'frame_groups', 404, 'Invalid page.', 'not_found');
      // Group names for the frame list were read before; this read is the list.
      click(document.querySelector('.tab-btn[data-tab="groups"]'));
      await vi.waitFor(() =>
        expect($('group-list-body').textContent).toContain('Invalid page.'),
      );
    });

    it('does not pull the owner back to the group list after they moved on', async () => {
      await openGroups();
      click(deleteButton(0));
      const release = api.hold('DELETE', 'frame_groups/group00000000001');
      click($('group-delete-confirm-yes'));
      await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
      click(document.querySelector('.tab-btn[data-tab="frames"]'));
      await vi.waitFor(() =>
        expect(cells(rows('frame-list-body')[0])[0]).toBe('Frame 1'),
      );
      release();
      await vi.waitFor(() =>
        expect($('settings-modal').dataset.changesSaved).toBe('true'),
      );
      await new Promise((r) => setTimeout(r, 20));
      expect(visible('frame-list-view')).toBe(true);
      expect(visible('group-list-view')).toBe(false);
    });

    it('closes the question when the view changes', async () => {
      await openGroups();
      click(deleteButton(0));
      click(document.querySelector('.tab-btn[data-tab="frames"]'));
      await vi.waitFor(() => expect(visible('frame-list-view')).toBe(true));
      expect($('group-delete-confirm').hidden).toBe(true);
    });
  });

  describe('answers that arrive late or out of order', () => {
    it('keeps the frame list on the last page asked for', async () => {
      await openFramesTab();
      const releaseSlow = api.hold('GET', 'frames', '?page[number]=2');
      const slow = mod.loadFrames(2);
      await mod.loadFrames(1);
      releaseSlow();
      await slow;
      expect($('frame-page-info').textContent).toBe('Page 1 of 2');
      expect(rows('frame-list-body')).toHaveLength(5);
      expect(cells(rows('frame-list-body')[0])[0]).toBe('Frame 1');
      // The next click goes to page 2, not page 3.
      click($('frame-page-next'));
      await vi.waitFor(() =>
        expect($('frame-page-info').textContent).toBe('Page 2 of 2'),
      );
    });

    it('keeps the group list on the last page asked for', async () => {
      await openGroups();
      const releaseSlow = api.hold('GET', 'frame_groups', '?page[number]=2');
      const slow = mod.loadGroups(2);
      await mod.loadGroups(1);
      releaseSlow();
      await slow;
      expect($('group-page-info').textContent).toBe('Page 1 of 2');
      expect(cells(rows('group-list-body')[0])[0]).toBe('Group 1');
    });

    it('shows no failure for a list page the owner already moved on from', async () => {
      await openFramesTab();
      api.refuseNext('GET', 'frames', 500, 'Down');
      const releaseSlow = api.hold('GET', 'frames', '?page[number]=2');
      const slow = mod.loadFrames(2);
      await mod.loadFrames(1);
      releaseSlow();
      await slow;
      expect($('frame-list-body').textContent).not.toContain(
        'Failed to load frames',
      );
      expect(rows('frame-list-body')).toHaveLength(5);
      expect($('frame-page-next').disabled).toBe(false);
    });

    it('shows no failure for a group page the owner already moved on from', async () => {
      await openGroups();
      api.refuseNext('GET', 'frame_groups', 500, 'Down');
      const releaseSlow = api.hold('GET', 'frame_groups', '?page[number]=2');
      const slow = mod.loadGroups(2);
      await mod.loadGroups(1);
      releaseSlow();
      await slow;
      expect($('group-list-body').textContent).not.toContain(
        'Failed to load groups',
      );
      expect(rows('group-list-body')).toHaveLength(5);
    });

    it('does not step back a page for an error that is not a missing page', async () => {
      await openGroups();
      click($('group-page-next'));
      await vi.waitFor(() =>
        expect($('group-page-info').textContent).toBe('Page 2 of 2'),
      );
      api.refuseNext('GET', 'frame_groups', 500, 'Down');
      await mod.loadGroups(2);
      expect($('group-list-body').textContent).toContain(
        'Failed to load groups',
      );
      expect($('group-page-info').textContent).toBe('Page 2 of 2');
    });

    it('shows no failure for a group form the owner already left', async () => {
      await openGroups();
      api.refuseNext('GET', 'frame_groups/group00000000001', 403, 'Denied');
      const releaseSlow = api.hold('GET', 'frame_groups/group00000000001');
      const slow = mod.openGroupEdit('group00000000001');
      click($('frames-detail-back'));
      await vi.waitFor(() => expect(visible('group-list-view')).toBe(true));
      releaseSlow();
      await slow;
      expect($('group-detail-view').textContent).not.toContain('Denied');
    });

    it('fills the frame form from the frame opened last', async () => {
      await openFramesTab();
      const releaseSlow = api.hold('GET', `frames/${api.state.frames[0].id}`);
      const slow = mod.openFrameEdit(api.state.frames[0].id);
      await mod.openFrameEdit(api.state.frames[1].id);
      releaseSlow();
      await slow;
      expect($('frame-name').value).toBe('Frame 2');
      expect($('frame-detail-title').textContent).toBe('Frame 2');
      click($('frames-detail-save'));
      await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
      expect(api.writes()[0].path).toBe(`frames/${api.state.frames[1].id}`);
    });

    it('fills the group form from the group opened last', async () => {
      await openGroups();
      const releaseSlow = api.hold('GET', 'frame_groups/group00000000001');
      const slow = mod.openGroupEdit('group00000000001');
      await mod.openGroupEdit('group00000000002');
      releaseSlow();
      await slow;
      expect($('group-name').value).toBe('Group 2');
    });

    it('does not fill a form the owner already left', async () => {
      await openFramesTab();
      const releaseSlow = api.hold('GET', `frames/${api.state.frames[0].id}`);
      const slow = mod.openFrameEdit(api.state.frames[0].id);
      click($('frames-detail-back'));
      await vi.waitFor(() => expect(visible('frame-list-view')).toBe(true));
      releaseSlow();
      await slow;
      expect($('frame-name').value).toBe('');
      expect($('frame-detail-title').textContent).toBe('');
    });

    it('shows no failure for a form the owner already left', async () => {
      await openFramesTab();
      api.refuseNext('GET', `frames/${api.state.frames[0].id}`, 403, 'Denied');
      const releaseSlow = api.hold('GET', `frames/${api.state.frames[0].id}`);
      const slow = mod.openFrameEdit(api.state.frames[0].id);
      click($('frames-detail-back'));
      await vi.waitFor(() => expect(visible('frame-list-view')).toBe(true));
      releaseSlow();
      await slow;
      expect($('frame-detail-view').textContent).not.toContain('Denied');
    });

    it('turns the paging buttons off while a page loads', async () => {
      await openFramesTab();
      const release = api.hold('GET', 'frames', '?page[number]=2');
      click($('frame-page-next'));
      expect($('frame-page-prev').disabled).toBe(true);
      expect($('frame-page-next').disabled).toBe(true);
      release();
      await vi.waitFor(() =>
        expect($('frame-page-info').textContent).toBe('Page 2 of 2'),
      );
      expect($('frame-page-prev').disabled).toBe(false);
      expect($('frame-page-next').disabled).toBe(true);
    });

    it('turns the group paging buttons off while a page loads', async () => {
      await openGroups();
      const release = api.hold('GET', 'frame_groups', '?page[number]=2');
      click($('group-page-next'));
      expect($('group-page-prev').disabled).toBe(true);
      expect($('group-page-next').disabled).toBe(true);
      release();
      await vi.waitFor(() =>
        expect($('group-page-info').textContent).toBe('Page 2 of 2'),
      );
      expect($('group-page-prev').disabled).toBe(false);
    });

    it('lets the owner go back after a later page fails to load', async () => {
      await openFramesTab();
      api.refuseNext('GET', 'frames', 500, 'Down');
      click($('frame-page-next'));
      await vi.waitFor(() =>
        expect($('frame-list-body').textContent).toContain(
          'Failed to load frames',
        ),
      );
      expect($('frame-page-prev').disabled).toBe(false);
      expect($('frame-page-next').disabled).toBe(true);
      click($('frame-page-prev'));
      await vi.waitFor(() =>
        expect($('frame-page-info').textContent).toBe('Page 1 of 2'),
      );
    });
  });

  describe('leaving the tab', () => {
    it('drops the form bar and brings back Save Changes on another tab', async () => {
      await openFrame(0);
      click(document.querySelector('.tab-btn[data-tab="display"]'));
      await vi.waitFor(() => expect(visible('main-actions')).toBe(true));
      expect(visible('frames-detail-actions')).toBe(false);
    });

    it('opens on the frame list again, not on the form or Groups', async () => {
      await openGroup(0);
      click(document.querySelector('.tab-btn[data-tab="display"]'));
      click(document.querySelector('.tab-btn[data-tab="frames"]'));
      await vi.waitFor(() => expect(visible('frame-list-view')).toBe(true));
      expect(visible('group-detail-view')).toBe(false);
      expect(visible('group-list-view')).toBe(false);
    });

    it('drops the form bar the moment the window opens again', async () => {
      // The first tap reads who is logged in before it loads anything; the
      // tap under test then finds the login and resets the views at once.
      click($('logo-icon'));
      await vi.waitFor(() =>
        expect(document.querySelector('.spinner')).toBeNull(),
      );
      await openFrame(0);
      click($('logo-icon'));
      // Before the settings finish loading.
      expect(visible('frames-detail-actions')).toBe(false);
      expect(visible('main-actions')).toBe(true);
    });

    it('opens on the frame list each time the window opens', async () => {
      await openFrame(0);
      click($('logo-icon'));
      await vi.waitFor(() => expect(visible('frame-list-view')).toBe(true));
      expect(visible('frame-detail-view')).toBe(false);
      expect(visible('frames-detail-actions')).toBe(false);
    });

    it('opens on the group list when the window opens on Groups', async () => {
      await openGroup(0);
      click($('logo-icon'));
      await vi.waitFor(() => expect(visible('group-list-view')).toBe(true));
      expect($('tab-groups').classList.contains('active')).toBe(true);
      expect(visible('group-detail-view')).toBe(false);
      expect(visible('frames-detail-actions')).toBe(false);
      expect(visible('main-actions')).toBe(true);
    });
  });
});
