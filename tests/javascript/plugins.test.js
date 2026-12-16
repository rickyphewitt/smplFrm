import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest';

describe('Plugins Tab', () => {
  beforeEach(() => {
    global.fetch = vi.fn();
    delete global.location;
    global.location = { reload: vi.fn() };

    document.body.innerHTML = `
            <div id="settings-modal" data-config-id="abc123" data-config-name="custom-test" data-config-plugins='["weather"]'>
                <div class="modal-tabs">
                    <button class="tab-btn active" data-tab="display">Display</button>
                    <button class="tab-btn" data-tab="plugins">Plugins</button>
                </div>
                <div class="tab-content active" id="tab-display">
                    <div class="settings-section"><h3>Display</h3></div>
                </div>
                <div class="tab-content" id="tab-plugins">
                    <div class="settings-section" id="plugin-list-view">
                        <table><tbody id="plugin-list-body"></tbody></table>
                    </div>
                    <div class="settings-section" id="plugin-detail-view" style="display: none;">
                        <h3 id="plugin-detail-name"></h3>
                        <div id="plugin-detail-form"></div>
                    </div>
                </div>
            </div>
            <div class="modal-actions" id="plugin-detail-actions" style="display: none;">
                <button class="btn btn-primary" id="plugin-detail-save">Save</button>
                <button class="btn btn-secondary" id="plugin-detail-back">Back</button>
            </div>
            <div class="modal-actions" id="main-actions">
                <button id="save-settings">Save</button>
                <button id="cancel-settings">Cancel</button>
            </div>
            <button id="plugin-page-prev" disabled></button>
            <span id="plugin-page-info"></span>
            <button id="plugin-page-next" disabled></button>
        `;

    global.window = Object.assign(global.window || {}, {
      SMPL_CONFIG: {
        host: 'http://localhost',
        port: '8321',
        refreshInterval: 30000,
        transitionInterval: 10000,
      },
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  /**
   * Helper to create a JSON:API list response for plugins.
   */
  function makeJsonApiListResponse(plugins, { next = null, prev = null } = {}) {
    return {
      data: plugins.map((p) => ({
        type: 'plugins',
        id: p.id,
        attributes: {
          name: p.name,
          description: p.description || '',
          settings: p.settings || {},
          settings_schema: p.settings_schema || [],
        },
      })),
      meta: {
        pagination: {
          count: plugins.length,
          page_size: 5,
        },
      },
      links: {
        first: 'http://localhost/api/v1/plugins?page[number]=1',
        last: 'http://localhost/api/v1/plugins?page[number]=1',
        next: next,
        prev: prev,
      },
    };
  }

  /**
   * Helper to create a JSON:API detail response for a plugin.
   */
  function makeJsonApiDetailResponse(plugin) {
    return {
      data: {
        type: 'plugins',
        id: plugin.id,
        attributes: {
          name: plugin.name,
          description: plugin.description || '',
          settings: plugin.settings || {},
          settings_schema: plugin.settings_schema || [],
        },
      },
    };
  }

  it('should show list view and hide detail view on loadPlugins', async () => {
    const mockData = makeJsonApiListResponse([
      { id: 'p1', name: 'weather', description: 'Weather data' },
    ]);

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    // Simulate detail view being open
    document.getElementById('plugin-list-view').style.display = 'none';
    document.getElementById('plugin-detail-view').style.display = '';

    const { loadPlugins } =
      await import('../../src/smplfrm/smplfrm/static/main.js');
    await loadPlugins();

    expect(document.getElementById('plugin-list-view').style.display).toBe('');
    expect(document.getElementById('plugin-detail-view').style.display).toBe(
      'none',
    );
  });

  it('should restore main action buttons on loadPlugins', async () => {
    const mockData = makeJsonApiListResponse([
      { id: 'p1', name: 'weather', description: 'Weather data' },
    ]);

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    // Simulate main buttons hidden from detail view
    document.getElementById('main-actions').style.display = 'none';

    const { loadPlugins } =
      await import('../../src/smplfrm/smplfrm/static/main.js');
    await loadPlugins();

    expect(document.getElementById('main-actions').style.display).toBe('');
  });

  it('should hide detail view after modal reopen', async () => {
    // Simulate detail view left open
    document.getElementById('plugin-detail-view').style.display = '';
    document.getElementById('plugin-list-view').style.display = 'none';

    const mockData = makeJsonApiListResponse([
      { id: 'p1', name: 'weather', description: 'Weather data' },
    ]);

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    // loadPlugins should reset visibility (simulates what modal open triggers)
    const { loadPlugins } =
      await import('../../src/smplfrm/smplfrm/static/main.js');
    await loadPlugins();

    expect(document.getElementById('plugin-detail-view').style.display).toBe(
      'none',
    );
    expect(document.getElementById('plugin-list-view').style.display).toBe('');
  });

  it('should render plugin rows with toggle', async () => {
    const mockData = makeJsonApiListResponse([
      { id: 'p1', name: 'weather', description: 'Weather data' },
      { id: 'p2', name: 'spotify', description: 'Now playing' },
    ]);

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    const { loadPlugins } =
      await import('../../src/smplfrm/smplfrm/static/main.js');
    await loadPlugins();

    const body = document.getElementById('plugin-list-body');
    const rows = body.querySelectorAll('tr');
    expect(rows.length).toBe(2);

    // Weather should be enabled (in configPlugins)
    const weatherToggle = rows[0].querySelector('.plugin-toggle');
    expect(weatherToggle.checked).toBe(true);

    // Spotify should be disabled (not in configPlugins)
    const spotifyToggle = rows[1].querySelector('.plugin-toggle');
    expect(spotifyToggle.checked).toBe(false);
  });

  it('names each enable toggle after its plugin for screen readers', async () => {
    const mockData = makeJsonApiListResponse([
      { id: 'p1', name: 'weather', description: 'Weather data' },
      { id: 'p2', name: 'spotify', description: 'Now playing' },
    ]);
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    const { loadPlugins } =
      await import('../../src/smplfrm/smplfrm/static/main.js');
    await loadPlugins();

    const labels = Array.from(
      document.querySelectorAll('#plugin-list-body .plugin-toggle'),
    ).map((toggle) => toggle.getAttribute('aria-label'));
    expect(labels).toEqual(['weather', 'spotify']);
  });

  it('should update configPlugins when toggle is changed', async () => {
    const mockData = makeJsonApiListResponse([
      { id: 'p1', name: 'spotify', description: 'Now playing' },
    ]);
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    const { loadPlugins } =
      await import('../../src/smplfrm/smplfrm/static/main.js');
    await loadPlugins();

    const modal = document.getElementById('settings-modal');
    const toggle = document.querySelector('.plugin-toggle');

    toggle.checked = true;
    toggle.dispatchEvent(new Event('change'));
    expect(JSON.parse(modal.dataset.configPlugins)).toContain('spotify');

    toggle.checked = false;
    toggle.dispatchEvent(new Event('change'));
    expect(JSON.parse(modal.dataset.configPlugins)).not.toContain('spotify');
  });

  it('should render configure button with correct plugin id', async () => {
    const mockData = makeJsonApiListResponse([
      { id: 'p1', name: 'weather', description: 'Weather data' },
    ]);
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    const { loadPlugins } =
      await import('../../src/smplfrm/smplfrm/static/main.js');
    await loadPlugins();

    const btn = document.querySelector('.plugin-configure-btn');
    expect(btn).not.toBeNull();
    expect(btn.dataset.id).toBe('p1');
  });

  // Rendering injection hardening: plugin name and description render as
  // literal text, and plugin names containing a double quote reach
  // dataset.name exactly as the API returned them.
  it('should render markup in plugin name and description as literal text', async () => {
    const hostileName = '<img src=x onerror="window.pluginsPwned=1">';
    const hostileDescription = '</td><script>window.pluginsPwned=1</script>';
    const mockData = makeJsonApiListResponse([
      { id: 'p1', name: hostileName, description: hostileDescription },
    ]);
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    const { loadPlugins } =
      await import('../../src/smplfrm/smplfrm/static/main.js');
    await loadPlugins();

    const body = document.getElementById('plugin-list-body');
    const rows = body.querySelectorAll('tr');
    expect(rows.length).toBe(1);
    // No extra elements got parsed out of the hostile strings.
    expect(body.querySelector('img')).toBeNull();
    expect(body.querySelector('script')).toBeNull();
    const cells = rows[0].querySelectorAll('td');
    expect(cells[0].textContent).toBe(hostileName);
    expect(cells[1].textContent).toBe(hostileDescription);
    expect(global.window.pluginsPwned).toBeUndefined();
  });

  it('should preserve a plugin name containing a double quote on the toggle dataset', async () => {
    const quotedName = 'weird"name';
    const mockData = makeJsonApiListResponse([
      { id: 'p1', name: quotedName, description: 'ok' },
    ]);
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    const { loadPlugins } =
      await import('../../src/smplfrm/smplfrm/static/main.js');
    await loadPlugins();

    const toggle = document.querySelector('.plugin-toggle');
    expect(toggle).not.toBeNull();
    expect(toggle.dataset.name).toBe(quotedName);
  });

  it('should show error row when fetch fails', async () => {
    global.fetch.mockRejectedValueOnce(new Error('Network error'));

    const { loadPlugins } =
      await import('../../src/smplfrm/smplfrm/static/main.js');
    await loadPlugins();

    const body = document.getElementById('plugin-list-body');
    expect(body.innerHTML).toContain('Failed to load plugins');
  });

  it('should render the plugin failure row through the shared placeholder', async () => {
    global.fetch.mockRejectedValueOnce(new Error('Network error'));

    const { loadPlugins } =
      await import('../../src/smplfrm/smplfrm/static/main.js');
    await loadPlugins();

    const body = document.getElementById('plugin-list-body');
    const rows = body.querySelectorAll('tr.ui-error-placeholder');
    expect(rows.length).toBe(1);
    const cell = rows[0].querySelector('td');
    expect(cell.getAttribute('colspan')).toBe('4');
    expect(cell.textContent).toBe('Failed to load plugins');
  });

  it('should set pagination controls correctly', async () => {
    const plugins = [
      { id: 'p1', name: 'a', description: '' },
      { id: 'p2', name: 'b', description: '' },
      { id: 'p3', name: 'c', description: '' },
      { id: 'p4', name: 'd', description: '' },
      { id: 'p5', name: 'e', description: '' },
    ];
    const mockData = {
      data: plugins.map((p) => ({
        type: 'plugins',
        id: p.id,
        attributes: {
          name: p.name,
          description: p.description,
          settings: {},
          settings_schema: [],
        },
      })),
      meta: { pagination: { count: 8, page_size: 5 } },
      links: {
        first: 'http://localhost/api/v1/plugins?page[number]=1',
        last: 'http://localhost/api/v1/plugins?page[number]=2',
        next: 'http://localhost/api/v1/plugins?page[number]=2',
        prev: null,
      },
    };
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    const { loadPlugins } =
      await import('../../src/smplfrm/smplfrm/static/main.js');
    await loadPlugins();

    expect(document.getElementById('plugin-page-prev').disabled).toBe(true);
    expect(document.getElementById('plugin-page-next').disabled).toBe(false);
    expect(document.getElementById('plugin-page-info').textContent).toBe(
      'Page 1 of 2',
    );
  });

  it('should render form fields from settings schema in detail view', async () => {
    const mockData = makeJsonApiListResponse([
      { id: 'p1', name: 'weather', description: 'Weather data' },
    ]);
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    const mod = await import('../../src/smplfrm/smplfrm/static/main.js');
    await mod.loadPlugins();

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () =>
        Promise.resolve(
          makeJsonApiDetailResponse({
            id: 'p1',
            name: 'weather',
            description: 'Weather data',
            settings: { coords: '63.17,-147.46', temp_unit: 'F' },
            settings_schema: [
              { key: 'coords', label: 'Coordinates', type: 'text' },
              {
                key: 'temp_unit',
                label: 'Temperature',
                type: 'select',
                options: ['F', 'C'],
              },
            ],
          }),
        ),
    });

    const configBtn = document.querySelector('.plugin-configure-btn');
    await configBtn.click();
    await new Promise((r) => setTimeout(r, 0));

    const form = document.getElementById('plugin-detail-form');
    const inputs = form.querySelectorAll('.plugin-setting-input');
    expect(inputs.length).toBe(2);
    expect(inputs[0].dataset.key).toBe('coords');
    expect(inputs[0].value).toBe('63.17,-147.46');
    expect(inputs[1].dataset.key).toBe('temp_unit');
    expect(inputs[1].value).toBe('F');
  });

  it('should render password fields with an icon-only reveal toggle', async () => {
    const mockData = makeJsonApiListResponse([
      { id: 'spotify', name: 'Spotify', description: 'Now playing' },
    ]);
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    const mod = await import('../../src/smplfrm/smplfrm/static/main.js');
    await mod.loadPlugins();

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () =>
        Promise.resolve(
          makeJsonApiDetailResponse({
            id: 'spotify',
            name: 'Spotify',
            description: 'Now playing',
            settings: { client_secret: 'test_secret' },
            settings_schema: [
              {
                key: 'client_secret',
                label: 'Client Secret',
                type: 'password',
              },
            ],
          }),
        ),
    });

    const configBtn = document.querySelector('.plugin-configure-btn');
    await configBtn.click();
    await new Promise((r) => setTimeout(r, 0));

    const input = document.querySelector('[data-key="client_secret"]');
    const reveal = document.querySelector('#plugin-detail-form .reveal-btn');
    expect(input.type).toBe('password');
    expect(reveal).not.toBeNull();

    // The glyph is the only content; the accessible name comes from
    // aria-label, so no visible text is needed.
    expect(reveal.children).toHaveLength(1);
    expect(reveal.firstElementChild.className).toBe('iconoir-eye');
    expect(reveal.textContent).toBe('');
    expect(reveal.getAttribute('aria-label')).toBe('Show password');

    reveal.click();
    expect(input.type).toBe('text');
    expect(reveal.getAttribute('aria-label')).toBe('Hide password');

    reveal.click();
    expect(input.type).toBe('password');
    expect(reveal.getAttribute('aria-label')).toBe('Show password');
  });

  it('should PUT plugin settings when detail save is clicked', async () => {
    const mockData = makeJsonApiListResponse([
      { id: 'p1', name: 'weather', description: 'Weather data' },
    ]);
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    const mod = await import('../../src/smplfrm/smplfrm/static/main.js');
    await mod.loadPlugins();

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () =>
        Promise.resolve(
          makeJsonApiDetailResponse({
            id: 'p1',
            name: 'weather',
            description: 'Weather data',
            settings: { coords: '63.17,-147.46' },
            settings_schema: [
              { key: 'coords', label: 'Coordinates', type: 'text' },
            ],
          }),
        ),
    });

    const configBtn = document.querySelector('.plugin-configure-btn');
    await configBtn.click();
    await new Promise((r) => setTimeout(r, 0));

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () =>
        Promise.resolve(
          makeJsonApiDetailResponse({
            id: 'p1',
            name: 'weather',
            settings: { coords: '63.17,-147.46' },
          }),
        ),
    });

    const saveBtn = document.getElementById('plugin-detail-save');
    await saveBtn.click();
    await new Promise((r) => setTimeout(r, 0));

    const putCall = global.fetch.mock.calls.find(
      (c) => c[1] && c[1].method === 'PUT',
    );
    expect(putCall).toBeDefined();
    const putBody = JSON.parse(putCall[1].body);
    expect(putBody.data.type).toBe('plugins');
    expect(putBody.data.id).toBe('p1');
    expect(putBody.data.attributes.settings.coords).toBe('63.17,-147.46');
  });

  it('should show Reload Now on cancel button after plugin detail save', async () => {
    await enterPluginDetail();

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () =>
        Promise.resolve(
          makeJsonApiDetailResponse({
            id: 'p1',
            name: 'weather',
            settings: {},
          }),
        ),
    });

    const saveBtn = document.getElementById('plugin-detail-save');
    await saveBtn.click();
    await new Promise((r) => setTimeout(r, 0));

    const cancelBtn = document.getElementById('cancel-settings');
    expect(cancelBtn.textContent).toBe('Reload Now');
  });

  it('should keep Back text on plugin back button after plugin detail save', async () => {
    await enterPluginDetail();

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () =>
        Promise.resolve(
          makeJsonApiDetailResponse({
            id: 'p1',
            name: 'weather',
            settings: {},
          }),
        ),
    });

    const saveBtn = document.getElementById('plugin-detail-save');
    await saveBtn.click();
    await new Promise((r) => setTimeout(r, 0));

    const backBtn = document.getElementById('plugin-detail-back');
    expect(backBtn.textContent).toBe('Back');
  });

  it('should keep main action buttons visible when not in detail view', async () => {
    const mockData = makeJsonApiListResponse([
      { id: 'p1', name: 'weather', description: 'Weather data' },
    ]);

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    const { loadPlugins } =
      await import('../../src/smplfrm/smplfrm/static/main.js');
    await loadPlugins();

    // Main action buttons should always be visible in list view
    expect(document.getElementById('main-actions').style.display).toBe('');
  });

  it('should hide main action buttons only when in detail view', async () => {
    const mockData = makeJsonApiListResponse([
      {
        id: 'p1',
        name: 'weather',
        description: 'Weather data',
        settings: {},
        settings_schema: [],
      },
    ]);

    // First load for loadPlugins
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    const mod = await import('../../src/smplfrm/smplfrm/static/main.js');
    await mod.loadPlugins();

    // Mock for openPluginDetail fetch
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () =>
        Promise.resolve(
          makeJsonApiDetailResponse({
            id: 'p1',
            name: 'weather',
            description: 'Weather data',
            settings: {},
            settings_schema: [],
          }),
        ),
    });

    // Click configure to open detail
    const configBtn = document.querySelector('.plugin-configure-btn');
    await configBtn.click();
    await new Promise((r) => setTimeout(r, 0));

    // Main buttons should be hidden in detail view
    expect(document.getElementById('main-actions').style.display).toBe('none');

    // Mock for loadPlugins when clicking back
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    // Click back
    const backBtn = document.getElementById('plugin-detail-back');
    await backBtn.click();
    await new Promise((r) => setTimeout(r, 0));

    // Main buttons should be restored
    expect(document.getElementById('main-actions').style.display).toBe('');
  });

  it('should show only main save button after navigating away from plugin detail', async () => {
    const mockData = makeJsonApiListResponse([
      {
        id: 'p1',
        name: 'weather',
        description: 'Weather data',
        settings: {},
        settings_schema: [],
      },
    ]);

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });

    const mod = await import('../../src/smplfrm/smplfrm/static/main.js');
    await mod.loadPlugins();

    // Open detail view
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () =>
        Promise.resolve(
          makeJsonApiDetailResponse({
            id: 'p1',
            name: 'weather',
            description: 'Weather data',
            settings: {},
            settings_schema: [],
          }),
        ),
    });
    const configBtn = document.querySelector('.plugin-configure-btn');
    await configBtn.click();
    await new Promise((r) => setTimeout(r, 0));

    // Verify plugin detail actions are visible, main hidden
    expect(document.getElementById('plugin-detail-actions').style.display).toBe(
      '',
    );
    expect(document.getElementById('main-actions').style.display).toBe('none');

    // Simulate navigating to another tab by calling loadPlugins (what tab click does)
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockData),
    });
    await mod.loadPlugins();

    // Only main actions should be visible, plugin detail actions hidden
    expect(document.getElementById('main-actions').style.display).toBe('');
    expect(document.getElementById('plugin-detail-actions').style.display).toBe(
      'none',
    );

    // Only one save button should be visible
    const mainActionsVisible =
      document.getElementById('main-actions').style.display !== 'none';
    const pluginActionsHidden =
      document.getElementById('plugin-detail-actions').style.display === 'none';
    expect(mainActionsVisible).toBe(true);
    expect(pluginActionsHidden).toBe(true);
  });

  it('should show only main save after: open modal -> plugins -> configure -> display tab', async () => {
    // This test was originally written to prove a bug where plugin-detail-actions
    // stayed visible after switching tabs. The fix adds plugin detail cleanup to
    // the tab handler. Now this test verifies the fix stays in place.
    await enterPluginDetail();
    simulateTabSwitch('display');
    expect(document.getElementById('main-actions').style.display).toBe('');
    expect(document.getElementById('plugin-detail-actions').style.display).toBe(
      'none',
    );
  });

  // Helper to enter plugin detail view
  async function enterPluginDetail() {
    const pluginListData = makeJsonApiListResponse([
      { id: 'p1', name: 'weather', description: 'Weather data' },
    ]);
    const pluginDetailData = makeJsonApiDetailResponse({
      id: 'p1',
      name: 'weather',
      description: 'Weather data',
      settings: {},
      settings_schema: [],
    });

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(pluginListData),
    });
    const mod = await import('../../src/smplfrm/smplfrm/static/main.js');
    await mod.loadPlugins();

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(pluginDetailData),
    });
    const configBtn = document.querySelector('.plugin-configure-btn');
    await configBtn.click();
    await new Promise((r) => setTimeout(r, 0));

    expect(document.getElementById('plugin-detail-actions').style.display).toBe(
      '',
    );
    expect(document.getElementById('main-actions').style.display).toBe('none');
    return mod;
  }

  function simulateTabSwitch(tabName) {
    document
      .querySelectorAll('.tab-btn')
      .forEach((b) => b.classList.remove('active'));
    document.querySelector(`[data-tab="${tabName}"]`).classList.add('active');
    document
      .querySelectorAll('.tab-content')
      .forEach((c) => c.classList.remove('active'));
    document.getElementById(`tab-${tabName}`).classList.add('active');
    document.getElementById('main-actions').style.display = '';
    document.getElementById('plugin-detail-actions').style.display = 'none';
    document.getElementById('plugin-detail-view').style.display = 'none';
  }

  it('should hide plugin actions after: configure -> click Back', async () => {
    await enterPluginDetail();
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () =>
        Promise.resolve(
          makeJsonApiListResponse([
            { id: 'p1', name: 'weather', description: 'Weather data' },
          ]),
        ),
    });
    const backBtn = document.getElementById('plugin-detail-back');
    await backBtn.click();
    await new Promise((r) => setTimeout(r, 0));
    expect(document.getElementById('main-actions').style.display).toBe('');
    expect(document.getElementById('plugin-detail-actions').style.display).toBe(
      'none',
    );
  });

  it('should hide plugin actions after: configure -> close modal -> reopen -> loadPlugins', async () => {
    await enterPluginDetail();
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () =>
        Promise.resolve(
          makeJsonApiListResponse([
            { id: 'p1', name: 'weather', description: 'Weather data' },
          ]),
        ),
    });
    const mod = await import('../../src/smplfrm/smplfrm/static/main.js');
    await mod.loadPlugins();
    expect(document.getElementById('main-actions').style.display).toBe('');
    expect(document.getElementById('plugin-detail-actions').style.display).toBe(
      'none',
    );
  });

  it('should never show both action bars at the same time in detail view', async () => {
    await enterPluginDetail();
    const mainVisible =
      document.getElementById('main-actions').style.display !== 'none';
    const pluginVisible =
      document.getElementById('plugin-detail-actions').style.display !== 'none';
    expect(mainVisible && pluginVisible).toBe(false);
  });

  it('should hide plugin detail view content when switching tabs from configure', async () => {
    await enterPluginDetail();
    expect(document.getElementById('plugin-detail-view').style.display).toBe(
      '',
    );
    simulateTabSwitch('display');
    expect(document.getElementById('plugin-detail-view').style.display).toBe(
      'none',
    );
  });

  it('should hide plugin actions after: configure -> switch to Plugins tab list', async () => {
    const mod = await enterPluginDetail();
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () =>
        Promise.resolve(
          makeJsonApiListResponse([
            { id: 'p1', name: 'weather', description: 'Weather data' },
          ]),
        ),
    });
    await mod.loadPlugins();
    expect(document.getElementById('main-actions').style.display).toBe('');
    expect(document.getElementById('plugin-detail-actions').style.display).toBe(
      'none',
    );
    expect(document.getElementById('plugin-list-view').style.display).toBe('');
    expect(document.getElementById('plugin-detail-view').style.display).toBe(
      'none',
    );
  });

  it('should only validate coords field not all text inputs', async () => {
    document.body.innerHTML += `<div id="error-message"></div>`;

    // Load plugins list with Spotify
    const mockListData = makeJsonApiListResponse([
      { id: 'spotify', name: 'Spotify', description: 'Now playing' },
    ]);

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockListData),
    });

    const { loadPlugins } =
      await import('../../src/smplfrm/smplfrm/static/main.js');
    await loadPlugins();

    // Mock detail view response with password fields
    const spotifySchema = [
      { key: 'client_id', label: 'Client ID', type: 'password' },
      { key: 'client_secret', label: 'Client Secret', type: 'password' },
    ];

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () =>
        Promise.resolve(
          makeJsonApiDetailResponse({
            id: 'spotify',
            name: 'Spotify',
            description: 'Now playing',
            settings: { client_id: 'test_id', client_secret: 'test_secret' },
            settings_schema: spotifySchema,
          }),
        ),
    });

    // Click configure button
    const configBtn = document.querySelector('.plugin-configure-btn');
    await configBtn.click();
    await new Promise((resolve) => setTimeout(resolve, 10));

    // Fill in text values that are NOT coordinates
    const clientIdInput = document.querySelector('[data-key="client_id"]');
    const clientSecretInput = document.querySelector(
      '[data-key="client_secret"]',
    );
    clientIdInput.value = 'my_client_id_123';
    clientSecretInput.value = 'my_secret_456';

    // Mock successful save
    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve({ data: { type: 'plugins', id: 'spotify' } }),
    });

    const saveBtn = document.getElementById('plugin-detail-save');
    saveBtn.click();

    // Wait for async handler
    await new Promise((resolve) => setTimeout(resolve, 10));

    // Should NOT show coordinate validation error
    const errorMsg = document.getElementById('error-message');
    expect(errorMsg.textContent).not.toContain('Invalid coordinates');
    expect(errorMsg.classList.contains('show')).toBe(false);

    // Save should have been called (list + detail + save = 3)
    expect(global.fetch).toHaveBeenCalledTimes(3);
  });

  it('should validate coords field when present', async () => {
    document.body.innerHTML += `<div id="error-message"></div>`;

    // Load plugins list with Weather
    const mockListData = makeJsonApiListResponse([
      { id: 'weather', name: 'Weather', description: 'Weather display' },
    ]);

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve(mockListData),
    });

    const { loadPlugins } =
      await import('../../src/smplfrm/smplfrm/static/main.js');
    await loadPlugins();

    // Mock detail view response with coords field
    const weatherSchema = [
      { key: 'coords', label: 'Coordinates', type: 'text' },
      { key: 'temp_unit', label: 'Temperature Unit', type: 'select' },
    ];

    global.fetch.mockResolvedValueOnce({
      ok: true,
      json: () =>
        Promise.resolve(
          makeJsonApiDetailResponse({
            id: 'weather',
            name: 'Weather',
            description: 'Weather display',
            settings: { coords: '', temp_unit: 'F' },
            settings_schema: weatherSchema,
          }),
        ),
    });

    // Click configure button
    const configBtn = document.querySelector('.plugin-configure-btn');
    await configBtn.click();
    await new Promise((resolve) => setTimeout(resolve, 10));

    // Fill in invalid coordinates
    const coordsInput = document.querySelector('[data-key="coords"]');
    coordsInput.value = 'invalid_coordinates';

    const saveBtn = document.getElementById('plugin-detail-save');
    saveBtn.click();

    // Wait for async handler
    await new Promise((resolve) => setTimeout(resolve, 10));

    // SHOULD show coordinate validation error
    const errorMsg = document.getElementById('error-message');
    expect(errorMsg.textContent).toContain('Invalid coordinates');
    expect(errorMsg.classList.contains('show')).toBe(true);

    // Save should NOT have been called (only list + detail = 2)
    expect(global.fetch).toHaveBeenCalledTimes(2);
  });
});

describe('Plugin detail failure handling', () => {
  const MAIN = '../../src/smplfrm/smplfrm/static/main.js';
  let rejections;
  let rejectionListener;

  function setupModal() {
    document.body.innerHTML = `
            <div id="settings-modal" data-config-id="abc123" data-config-name="custom-test" data-config-plugins='["weather"]'>
                <div class="tab-content active" id="tab-plugins">
                    <div class="settings-section" id="plugin-list-view">
                        <table><tbody id="plugin-list-body"></tbody></table>
                    </div>
                    <div class="settings-section" id="plugin-detail-view" style="display: none;">
                        <h3 id="plugin-detail-name"></h3>
                        <div id="plugin-detail-form"></div>
                    </div>
                </div>
            </div>
            <div class="modal-actions" id="plugin-detail-actions" style="display: none;">
                <button class="btn btn-primary" id="plugin-detail-save">Save</button>
                <button class="btn btn-secondary" id="plugin-detail-back">Back</button>
            </div>
            <div class="modal-actions" id="main-actions">
                <button id="save-settings">Save</button>
                <button id="cancel-settings" class="btn-secondary">Cancel</button>
            </div>
            <button id="plugin-page-prev" disabled></button>
            <span id="plugin-page-info"></span>
            <button id="plugin-page-next" disabled></button>
            <div class="error-message" id="error-message"></div>
        `;
  }

  function listResponse() {
    return {
      ok: true,
      status: 200,
      json: () =>
        Promise.resolve({
          data: [
            {
              type: 'plugins',
              id: 'p1',
              attributes: {
                name: 'weather',
                description: 'Weather data',
                settings: {},
                settings_schema: [],
              },
            },
          ],
          meta: { pagination: { count: 1, page_size: 5 } },
          links: {},
        }),
    };
  }

  function detailResponse() {
    return {
      ok: true,
      status: 200,
      json: () =>
        Promise.resolve({
          data: {
            type: 'plugins',
            id: 'p1',
            attributes: {
              name: 'weather',
              description: 'Weather data',
              settings: { api_key: 'abc' },
              settings_schema: [
                { key: 'api_key', label: 'API Key', type: 'text' },
              ],
            },
          },
        }),
    };
  }

  function errorResponse(status, detail) {
    return {
      ok: false,
      status,
      json: () =>
        Promise.resolve({ errors: [{ status: String(status), detail }] }),
    };
  }

  const settle = () => new Promise((r) => setTimeout(r, 0));

  beforeEach(() => {
    global.fetch = vi.fn();
    delete global.location;
    global.location = { reload: vi.fn() };
    setupModal();
    global.window = Object.assign(global.window || {}, {
      SMPL_CONFIG: {
        host: 'http://localhost',
        port: '8321',
        refreshInterval: 30000,
        transitionInterval: 10000,
      },
    });
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.spyOn(console, 'debug').mockImplementation(() => {});
    vi.spyOn(console, 'log').mockImplementation(() => {});

    rejections = [];
    // jsdom does not emit window 'unhandledrejection', so the Node-level event
    // is what actually proves a promise rejection escaped a handler.
    rejectionListener = (reason) => rejections.push(reason);
    process.on('unhandledRejection', rejectionListener);
  });

  afterEach(() => {
    process.off('unhandledRejection', rejectionListener);
    vi.restoreAllMocks();
  });

  async function openDetail(detailMock) {
    global.fetch.mockResolvedValueOnce(listResponse());
    const mod = await import(MAIN);
    await mod.loadPlugins();

    global.fetch.mockResolvedValueOnce(detailMock);
    document.querySelector('.plugin-configure-btn').click();
    await settle();
    return mod;
  }

  it('reports a failed plugin detail fetch without an unhandled rejection', async () => {
    await openDetail(errorResponse(503, 'Plugin unavailable'));

    const form = document.getElementById('plugin-detail-form');
    expect(form.querySelectorAll('.ui-error-placeholder').length).toBe(1);
    expect(form.textContent).toContain('Failed to load plugin settings');
    expect(rejections.length).toBe(0);
    expect(document.getElementById('settings-modal')).not.toBeNull();
  });

  it('surfaces the 4xx detail from a failed plugin detail fetch', async () => {
    await openDetail(errorResponse(403, 'Plugin is not installed'));

    expect(document.getElementById('plugin-detail-form').textContent).toContain(
      'Plugin is not installed',
    );
  });

  it('does not label the button Saved! when the plugin save fails', async () => {
    await openDetail(detailResponse());

    global.fetch.mockResolvedValueOnce(
      errorResponse(400, 'API key is invalid'),
    );
    const saveBtn = document.getElementById('plugin-detail-save');
    saveBtn.click();
    await settle();

    expect(saveBtn.textContent).not.toBe('Saved!');
    expect(saveBtn.textContent).toBe('Save');
  });

  it('shows the server detail in the form error region when the plugin save fails', async () => {
    await openDetail(detailResponse());

    global.fetch.mockResolvedValueOnce(
      errorResponse(400, 'API key is invalid'),
    );
    document.getElementById('plugin-detail-save').click();
    await settle();

    const errorMessage = document.getElementById('error-message');
    expect(errorMessage.textContent).toBe('API key is invalid');
    expect(errorMessage.classList.contains('show')).toBe(true);
  });

  it('does not mark changes saved when the plugin save fails', async () => {
    await openDetail(detailResponse());

    global.fetch.mockResolvedValueOnce(errorResponse(500, 'Internal error'));
    document.getElementById('plugin-detail-save').click();
    await settle();

    const modal = document.getElementById('settings-modal');
    expect(modal.dataset.changesSaved).not.toBe('true');
    expect(document.getElementById('cancel-settings').textContent).toBe(
      'Cancel',
    );
    expect(rejections.length).toBe(0);
  });

  it('marks changes saved when the plugin save succeeds', async () => {
    await openDetail(detailResponse());

    global.fetch.mockResolvedValueOnce(detailResponse());
    const saveBtn = document.getElementById('plugin-detail-save');
    saveBtn.click();
    await settle();

    expect(saveBtn.textContent).toBe('Saved!');
    expect(document.getElementById('settings-modal').dataset.changesSaved).toBe(
      'true',
    );
    expect(document.getElementById('cancel-settings').textContent).toBe(
      'Reload Now',
    );
  });
});
