/**
 * Login, first-run setup, log out and the Account tab of the settings window.
 *
 * Uses the real template markup and main.js, with a small in-memory fake of
 * the server's account routes. Each case checks what the screen shows and
 * the requests it sends.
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
const RESILIENT_PATH = '../../src/smplfrm/smplfrm/static/resilientFetch.js';
const SESSION_END_PATH = '../../src/smplfrm/smplfrm/static/sessionEnd.js';

const USER_ID = 'Us4rAb9Cd2Ef5GhJ';
const OWN_SESSION = 'Se5sAb8Cd1Ef4GhK';
const EMAIL = 'admin@example.com';
const PASSWORD = 'correct horse battery staple';
const SETUP_CODE = 'K7Q4MZ2P';
const AGENT =
  'Mozilla/5.0 (iPad; CPU OS 18_0 like Mac OS X) AppleWebKit/605.1.15';
const PAGE_SIZE = 5;

function loadTemplateHtml() {
  const raw = readFileSync(TEMPLATE_PATH, 'utf-8')
    .replace(/\{%.*?%\}/g, '')
    .replace(/\{\{.*?\}\}/g, '');
  return raw.replace(/<script[\s\S]*?<\/script>/g, '');
}

const error = (status, code, detail) => ({
  status,
  body: { errors: [{ status: String(status), code, detail }] },
});

/** A small stand-in for the server's account routes. */
function createServer() {
  const state = {
    adminExists: true,
    loggedIn: false,
    grant: false,
    userCreated: false,
    password: PASSWORD,
    sessions: [OWN_SESSION],
    calls: [],
    // Answers the next matching request with this answer, once.
    refusals: [],
    holds: [],
  };

  const sessionResource = (id, n) => ({
    type: 'sessions',
    id,
    attributes: {
      created: '2026-12-20T10:00:00Z',
      last_seen: `2026-12-2${n % 10}T11:00:00Z`,
      user_agent: AGENT,
      ip: `192.168.1.${n + 1}`,
    },
    relationships: { user: { data: { type: 'users', id: USER_ID } } },
  });

  const list = (ids, n) => {
    const pages = Math.max(1, Math.ceil(ids.length / PAGE_SIZE));
    if (n > pages) return error(404, 'not_found', 'Invalid page.');
    const slice = ids.slice((n - 1) * PAGE_SIZE, n * PAGE_SIZE);
    return {
      status: 200,
      body: {
        data: slice.map((id) => sessionResource(id, ids.indexOf(id))),
        links: { prev: n > 1 ? 'prev' : null, next: n < pages ? 'next' : null },
        meta: { pagination: { page: n, pages, count: ids.length } },
      },
    };
  };

  const notSignedIn = () =>
    state.adminExists
      ? error(401, 'authentication_required', 'Log in to continue.')
      : error(
          401,
          'setup_required',
          'No account exists yet. Create the first account with the setup code from the server log.',
        );

  function handle(method, path, params, body) {
    const refusal = state.refusals.findIndex(
      (r) => r.method === method && r.path === path,
    );
    if (refusal >= 0) return state.refusals.splice(refusal, 1)[0].answer;

    const [type, id] = path.split('/');
    const attributes = body?.data?.attributes ?? {};

    if (type === 'sessions' && method === 'GET') {
      if (!state.loggedIn) return notSignedIn();
      return list(state.sessions, Number(params.get('page[number]') || 1));
    }
    if (type === 'sessions' && method === 'DELETE') {
      if (!state.loggedIn) return notSignedIn();
      if (!state.sessions.includes(id)) {
        return error(403, 'forbidden', 'Access denied');
      }
      state.sessions = state.sessions.filter((s) => s !== id);
      if (id === OWN_SESSION) state.loggedIn = false;
      return { status: 204, body: null };
    }
    if (type === 'login') {
      if (
        attributes.username === EMAIL &&
        attributes.password === state.password
      ) {
        state.loggedIn = true;
        return { status: 201, body: { data: sessionResource(OWN_SESSION, 0) } };
      }
      return error(
        401,
        'invalid_credentials',
        'Email or password is incorrect.',
      );
    }
    if (type === 'logout') {
      if (!state.loggedIn) return notSignedIn();
      state.loggedIn = false;
      return { status: 204, body: null };
    }
    if (type === 'users' && method === 'GET') {
      if (!state.loggedIn) return notSignedIn();
      return {
        status: 200,
        body: {
          data: {
            type: 'users',
            id: USER_ID,
            attributes: { username: EMAIL, groups: ['admin'] },
          },
        },
      };
    }
    if (type === 'setups') {
      if (state.adminExists) return error(403, 'forbidden', 'Access denied');
      if (attributes.setup_code !== SETUP_CODE) {
        return error(403, 'setup_code_invalid', 'The setup code is wrong.');
      }
      state.grant = true;
      return {
        status: 201,
        body: { data: { type: 'setups', id: 'Gr4nTAb9Cd2Ef5Gh' } },
      };
    }
    if (type === 'users' && method === 'POST') {
      if (!state.grant) return error(403, 'forbidden', 'Access denied');
      if (!String(attributes.username).includes('@')) {
        return error(400, 'username_invalid', 'Enter a valid email address.');
      }
      state.userCreated = true;
      return {
        status: 201,
        body: {
          data: {
            type: 'users',
            id: USER_ID,
            attributes: { username: attributes.username, groups: ['admin'] },
          },
        },
      };
    }
    if (type === 'passwords' && method === 'PUT') {
      const doc = {
        status: 200,
        body: {
          data: {
            type: 'passwords',
            id: USER_ID,
            relationships: { user: { data: { type: 'users', id: USER_ID } } },
          },
        },
      };
      if (state.loggedIn) {
        if (attributes.current_password !== state.password) {
          return error(
            400,
            'current_password_invalid',
            'The current password is wrong.',
          );
        }
        state.password = attributes.new_password;
        return doc;
      }
      if (!state.grant || !state.userCreated) {
        return state.adminExists || state.grant
          ? error(403, 'forbidden', 'Access denied')
          : error(401, 'setup_required', 'Set up first.');
      }
      state.adminExists = true;
      state.grant = false;
      state.password = attributes.new_password;
      return doc;
    }
    return { status: 200, body: { data: null } };
  }

  async function fetchImpl(url, options = {}) {
    const method = (options.method || 'GET').toUpperCase();
    const parsed = new URL(url);
    const path = parsed.pathname.replace(/^\/api\/v1\//, '');
    const body = options.body ? JSON.parse(options.body) : undefined;
    state.calls.push({
      method,
      path,
      query: parsed.search,
      body,
      headers: options.headers,
    });
    const result = handle(method, path, parsed.searchParams, body);
    const holdIndex = state.holds.findIndex(
      (h) => h.method === method && h.path === path,
    );
    if (holdIndex >= 0) {
      const [hold] = state.holds.splice(holdIndex, 1);
      await hold.gate;
    }
    const headers = { 'Content-Type': 'application/vnd.api+json' };
    if (result.retryAfter !== undefined) {
      headers['Retry-After'] = String(result.retryAfter);
    }
    return {
      ok: result.status >= 200 && result.status < 300,
      status: result.status,
      headers: new Headers(headers),
      json: () => Promise.resolve(result.body),
      clone() {
        return this;
      },
    };
  }

  /** Answers the next matching request with an error. */
  const refuseNext = (method, path, status, code, detail, retryAfter) =>
    state.refusals.push({
      method,
      path,
      answer: { ...error(status, code, detail), retryAfter },
    });
  /** Holds the next matching request; returns the function that frees it. */
  const hold = (method, path) => {
    let release;
    const gate = new Promise((done) => (release = done));
    state.holds.push({ method, path, gate });
    return release;
  };
  const calls = (method, path) =>
    state.calls.filter((c) => c.method === method && c.path === path);
  return { state, fetchImpl, refuseNext, hold, calls };
}

describe('Login, setup and the Account tab', () => {
  let window, document, server, mod;

  const $ = (id) => document.getElementById(id);
  const click = (el) =>
    el.dispatchEvent(new window.Event('click', { bubbles: true }));
  const tab = (name) => document.querySelector(`.tab-btn[data-tab="${name}"]`);
  const visible = (id) => !$(id).hidden;
  const type = (id, value) => {
    $(id).value = value;
    $(id).dispatchEvent(new window.Event('input', { bubbles: true }));
  };
  const submit = (formId) =>
    $(formId).dispatchEvent(
      new window.Event('submit', { bubbles: true, cancelable: true }),
    );
  const settle = () => new Promise((done) => setTimeout(done, 0));
  const rows = () => Array.from($('session-list-body').querySelectorAll('tr'));
  const cells = (row) =>
    Array.from(row.querySelectorAll('td')).map((c) => c.textContent.trim());
  const screens = () =>
    [
      'auth-probe',
      'login-form',
      'setup-code-form',
      'setup-email-form',
      'setup-password-form',
    ].filter(visible);
  const settingsShown = () => !document.querySelector('.modal-tabs').hidden;

  /** Taps the icon and waits until the window stops loading. */
  async function tap() {
    click($('logo-icon'));
    await vi.waitFor(() =>
      expect(document.querySelector('.spinner')).toBeNull(),
    );
  }

  async function logIn() {
    type('login-email', EMAIL);
    type('login-password', PASSWORD);
    submit('login-form');
    await vi.waitFor(() => expect(settingsShown()).toBe(true));
    await vi.waitFor(() =>
      expect(document.querySelector('.spinner')).toBeNull(),
    );
  }

  /** Opens the window and logs in. */
  async function openLoggedIn() {
    await tap();
    await logIn();
  }

  async function openAccount() {
    click(tab('account'));
    await vi.waitFor(() => expect(rows().length).toBeGreaterThan(0));
    await vi.waitFor(() => expect($('account-name').textContent).not.toBe(''));
  }

  /** Walks setup steps 1 to 3 as far as asked. */
  async function runSetup(upTo = 3) {
    type('setup-code', SETUP_CODE);
    submit('setup-code-form');
    await vi.waitFor(() => expect(visible('setup-email-form')).toBe(true));
    if (upTo < 2) return;
    type('setup-email', EMAIL);
    submit('setup-email-form');
    await vi.waitFor(() => expect(visible('setup-password-form')).toBe(true));
    if (upTo < 3) return;
    type('setup-password', PASSWORD);
    submit('setup-password-form');
    await vi.waitFor(() => expect(visible('login-form')).toBe(true));
  }

  async function startPage() {
    vi.resetModules();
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
    mod = await import(MAIN_PATH);
    mod.init();
  }

  beforeEach(async () => {
    server = createServer();
    global.fetch = vi.fn(server.fetchImpl);
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.spyOn(console, 'log').mockImplementation(() => {});
    vi.spyOn(console, 'debug').mockImplementation(() => {});
    await startPage();
  });

  afterEach(async () => {
    (await import(SESSION_END_PATH))._resetSessionEndHandlers();
    vi.restoreAllMocks();
    vi.resetModules();
  });

  describe('opening the window', () => {
    it('makes no account request at page load', () => {
      expect(server.calls('GET', 'sessions')).toHaveLength(0);
    });

    it('shows only a spinner while it asks who is logged in', async () => {
      const release = server.hold('GET', 'sessions');

      click($('logo-icon'));
      await vi.waitFor(() => expect(visible('auth-probe')).toBe(true));

      expect($('auth-probe').querySelector('.spinner')).not.toBeNull();
      expect(settingsShown()).toBe(false);
      expect($('config-picker-item').hidden).toBe(true);
      expect($('main-actions').hidden).toBe(true);
      document
        .querySelectorAll('.tab-content')
        .forEach((panel) => expect(panel.hidden).toBe(true));
      release();
      await vi.waitFor(() => expect(visible('login-form')).toBe(true));
    });

    it('makes no admin call before a login exists', async () => {
      await tap();

      // The photo loop reads images on its own; the window reads nothing else.
      expect(
        server.state.calls
          .map((c) => `${c.method} ${c.path}`)
          .filter((call) => call !== 'GET images'),
      ).toEqual(['GET sessions']);
    });

    it('makes one probe on each tap while it holds no login', async () => {
      await tap();
      click($('close-modal'));
      await tap();

      expect(server.calls('GET', 'sessions')).toHaveLength(2);
    });

    it('makes no probe on a tap that finds a login', async () => {
      await openLoggedIn();
      const before = server.state.calls.length;
      click($('close-modal'));

      click($('logo-icon'));
      await vi.waitFor(() =>
        expect(server.state.calls.length).toBeGreaterThan(before),
      );

      expect(server.calls('GET', 'sessions')).toHaveLength(1);
    });

    it('goes straight to the settings when the probe finds a login', async () => {
      server.state.loggedIn = true;

      await tap();

      expect(settingsShown()).toBe(true);
      expect(screens()).toEqual([]);
      expect($('logout-btn').hidden).toBe(false);
    });

    it.each([
      ['a 503', 503, 'server_error', 'Down', undefined],
      ['a 429', 429, 'throttled', 'Request was throttled.', 900],
    ])(
      'shows one line and Try again after %s',
      async (_, status, code, detail, wait) => {
        server.refuseNext('GET', 'sessions', status, code, detail, wait);

        await tap();

        expect(screens()).toEqual(['auth-probe']);
        expect($('auth-probe-error').hidden).toBe(false);
        expect($('auth-probe-error').textContent).toContain(
          status === 429
            ? 'Request was throttled.'
            : 'Could not reach the server.',
        );
        expect($('auth-retry').hidden).toBe(false);
        expect(settingsShown()).toBe(false);
      },
    );

    it('makes one try on a 429, with no wait and no toast', async () => {
      server.refuseNext('GET', 'sessions', 429, 'throttled', 'Slow down.', 900);

      await tap();

      expect(server.calls('GET', 'sessions')).toHaveLength(1);
      expect(document.getElementById('rate-limit-toast')).toBeNull();
    });

    it('shows a network failure as the same line', async () => {
      global.fetch.mockRejectedValueOnce(new TypeError('Failed to fetch'));

      await tap();

      expect($('auth-probe-error').textContent).toContain(
        'Could not reach the server.',
      );
    });

    it('probes once more on Try again and then shows the login form', async () => {
      server.refuseNext('GET', 'sessions', 503, 'server_error', 'Down');
      await tap();

      click($('auth-retry'));
      await vi.waitFor(() => expect(visible('login-form')).toBe(true));

      expect(server.calls('GET', 'sessions')).toHaveLength(2);
    });

    it('loads the settings after Try again finds a login', async () => {
      server.state.loggedIn = true;
      server.refuseNext('GET', 'sessions', 503, 'server_error', 'Down');
      await tap();

      click($('auth-retry'));
      await vi.waitFor(() => expect(settingsShown()).toBe(true));
      await vi.waitFor(() =>
        expect(server.calls('GET', 'themes').length).toBeGreaterThan(0),
      );
    });

    it('keeps the window usable: Escape closes it from a login screen', async () => {
      await tap();

      document.dispatchEvent(
        new window.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }),
      );

      expect($('settings-modal').classList.contains('open')).toBe(false);
    });
  });

  describe('the login form', () => {
    it('is a real form with a field for the email and one for the password', async () => {
      await tap();

      expect(visible('login-form')).toBe(true);
      expect($('login-form').tagName).toBe('FORM');
      expect($('login-form').hasAttribute('novalidate')).toBe(true);
      expect($('login-email').type).toBe('email');
      expect($('login-password').type).toBe('password');
      expect($('login-submit').type).toBe('submit');
    });

    it('sets the typing hints for an iPad and the two autocomplete values', async () => {
      await tap();

      const email = $('login-email');
      expect(email.getAttribute('autocapitalize')).toBe('off');
      expect(email.getAttribute('autocorrect')).toBe('off');
      expect(email.getAttribute('spellcheck')).toBe('false');
      expect(email.getAttribute('autocomplete')).toBe('username');
      expect($('login-password').getAttribute('autocomplete')).toBe(
        'current-password',
      );
    });

    it('gives every other form no autocomplete value but the same hints', () => {
      [
        'setup-email',
        'password-current',
        'password-new',
        'setup-password',
      ].forEach((id) => expect($(id).hasAttribute('autocomplete')).toBe(false));
      ['setup-code-form', 'setup-email-form', 'setup-password-form'].forEach(
        (id) => expect($(id).hasAttribute('novalidate')).toBe(true),
      );
      expect($('setup-email').type).toBe('email');
      expect($('setup-email').getAttribute('autocapitalize')).toBe('off');
      expect($('setup-email').getAttribute('autocorrect')).toBe('off');
      expect($('setup-email').getAttribute('spellcheck')).toBe('false');
      ['setup-password', 'password-current', 'password-new'].forEach((id) =>
        expect($(id).type).toBe('password'),
      );
    });

    it('has no show-password button on the login or current-password field', () => {
      expect(
        $('login-password').parentElement.querySelector('.reveal-btn'),
      ).toBeNull();
      expect(
        $('password-current').parentElement.querySelector('.reveal-btn'),
      ).toBeNull();
    });

    it('sends the email and password, with the token, then opens on Display', async () => {
      window.document.cookie = 'smplfrm_csrf=tok123';
      await tap();

      await logIn();

      const [login] = server.calls('POST', 'login');
      expect(login.body).toEqual({
        data: {
          type: 'sessions',
          attributes: { username: EMAIL, password: PASSWORD },
        },
      });
      expect(login.headers['X-CSRFToken']).toBe('tok123');
      expect(login.headers['Content-Type']).toBe('application/vnd.api+json');
      expect(tab('display').classList.contains('active')).toBe(true);
      expect(screens()).toEqual([]);
      expect($('login-password').value).toBe('');
      await vi.waitFor(() =>
        expect(server.calls('GET', 'themes').length).toBeGreaterThan(0),
      );
    });

    it('shows the server text on a line under the fields and stays', async () => {
      await tap();
      type('login-email', EMAIL);
      type('login-password', 'wrong password');

      submit('login-form');
      await vi.waitFor(() => expect($('login-error').hidden).toBe(false));

      expect($('login-error').textContent).toBe(
        'Email or password is incorrect.',
      );
      expect(visible('login-form')).toBe(true);
      expect($('error-message').classList.contains('show')).toBe(false);
      expect($('login-submit').disabled).toBe(false);
    });

    it('clears the line on the next submit', async () => {
      await tap();
      type('login-email', EMAIL);
      type('login-password', 'wrong password');
      submit('login-form');
      await vi.waitFor(() => expect($('login-error').hidden).toBe(false));

      const release = server.hold('POST', 'login');
      submit('login-form');

      expect($('login-error').hidden).toBe(true);
      release();
      await vi.waitFor(() => expect($('login-error').hidden).toBe(false));
    });

    it('clears the line when a field changes', async () => {
      await tap();
      type('login-email', EMAIL);
      type('login-password', 'wrong password');
      submit('login-form');
      await vi.waitFor(() => expect($('login-error').hidden).toBe(false));

      type('login-password', 'wrong passwor');

      expect($('login-error').hidden).toBe(true);
    });

    it('shows the wait text for a 429, after one try, with no toast', async () => {
      await tap();
      server.refuseNext(
        'POST',
        'login',
        429,
        'throttled',
        'Request was throttled.',
        900,
      );
      type('login-email', EMAIL);
      type('login-password', PASSWORD);

      submit('login-form');
      await vi.waitFor(() => expect($('login-error').hidden).toBe(false));

      expect($('login-error').textContent).toBe(
        'Too many tries. Try again in about 15 minutes.',
      );
      expect(server.calls('POST', 'login')).toHaveLength(1);
      expect($('login-submit').disabled).toBe(false);
      expect(document.getElementById('rate-limit-toast')).toBeNull();
      expect($('app-toast')).toBeNull();
    });

    it('rounds the wait up to whole minutes', async () => {
      await tap();
      server.refuseNext('POST', 'login', 429, 'throttled', 'x', 61);

      submit('login-form');
      await vi.waitFor(() => expect($('login-error').hidden).toBe(false));

      expect($('login-error').textContent).toBe(
        'Too many tries. Try again in about 2 minutes.',
      );
    });

    it('shows the address text the server gives for a wrong address', async () => {
      await tap();
      const detail =
        "This address does not match the server's address setting. Open the address you set up.";
      server.refuseNext('POST', 'login', 403, 'csrf_failed', detail);

      submit('login-form');
      await vi.waitFor(() => expect($('login-error').hidden).toBe(false));

      expect($('login-error').textContent).toBe(detail);
    });

    it('shows a fixed line when the server is down', async () => {
      await tap();
      server.refuseNext('POST', 'login', 503, 'server_error', 'Internal');

      submit('login-form');
      await vi.waitFor(() => expect($('login-error').hidden).toBe(false));

      expect($('login-error').textContent).toBe('Could not log in. Try again.');
    });

    it('does not start a second login while one runs', async () => {
      await tap();
      const release = server.hold('POST', 'login');
      type('login-email', EMAIL);
      type('login-password', PASSWORD);

      submit('login-form');
      expect($('login-submit').disabled).toBe(true);
      release();
      await vi.waitFor(() => expect(settingsShown()).toBe(true));

      expect(server.calls('POST', 'login')).toHaveLength(1);
    });
  });

  describe('first-run setup', () => {
    beforeEach(() => {
      server.state.adminExists = false;
    });

    it('starts at the setup code when no account can log in', async () => {
      await tap();

      expect(screens()).toEqual(['setup-code-form']);
      expect($('setup-code-form').textContent).toContain(
        'Enter the setup code from the server log.',
      );
      expect($('logout-btn').hidden).toBe(true);
    });

    it('sends the code, then the email, then the password, and ends at login', async () => {
      await tap();

      await runSetup();

      expect(server.calls('POST', 'setups')[0].body).toEqual({
        data: { type: 'setups', attributes: { setup_code: SETUP_CODE } },
      });
      expect(server.calls('POST', 'users')[0].body).toEqual({
        data: { type: 'users', attributes: { username: EMAIL } },
      });
      expect(server.calls('PUT', `passwords/${USER_ID}`)[0].body).toEqual({
        data: {
          type: 'passwords',
          id: USER_ID,
          attributes: { new_password: PASSWORD },
          relationships: { user: { data: { type: 'users', id: USER_ID } } },
        },
      });
      expect(server.calls('POST', 'login')).toHaveLength(0);
      expect(server.state.loggedIn).toBe(false);
    });

    it('sends the code as typed, leaving case and dashes to the server', async () => {
      await tap();
      type('setup-code', 'k7q4-mz2p');
      submit('setup-code-form');
      await vi.waitFor(() =>
        expect(server.calls('POST', 'setups')).toHaveLength(1),
      );

      expect(
        server.calls('POST', 'setups')[0].body.data.attributes.setup_code,
      ).toBe('k7q4-mz2p');
    });

    it('fills the email on the login form after step 3, with the password empty', async () => {
      await tap();

      await runSetup();

      expect($('login-email').value).toBe(EMAIL);
      expect($('login-password').value).toBe('');
      expect($('login-notice').textContent).toBe('Account created. Log in.');
      expect(document.activeElement).toBe($('login-password'));
    });

    it('keeps the address in the page only: no storage, no cookie, gone on reload', async () => {
      await tap();
      await runSetup();

      expect(window.localStorage.length).toBe(0);
      expect(window.sessionStorage.length).toBe(0);
      expect(window.document.cookie).not.toContain('admin');

      await startPage();
      await tap();

      expect(visible('login-form')).toBe(true);
      expect($('login-email').value).toBe('');
      expect($('login-notice').hidden).toBe(true);
    });

    it('logs in with the new account afterwards', async () => {
      await tap();
      await runSetup();

      type('login-password', PASSWORD);
      submit('login-form');

      await vi.waitFor(() => expect(settingsShown()).toBe(true));
    });

    it('shows the server text for a wrong code and stays on step 1', async () => {
      await tap();
      type('setup-code', 'WRONGCODE');

      submit('setup-code-form');
      await vi.waitFor(() => expect($('setup-code-error').hidden).toBe(false));

      expect($('setup-code-error').textContent).toBe(
        'The setup code is wrong.',
      );
      expect(screens()).toEqual(['setup-code-form']);
      expect(server.calls('GET', 'sessions')).toHaveLength(1);
    });

    it('shows the server text for a bad email and stays on step 2', async () => {
      await tap();
      await runSetup(1);
      type('setup-email', 'not an address');

      submit('setup-email-form');
      await vi.waitFor(() => expect($('setup-email-error').hidden).toBe(false));

      expect($('setup-email-error').textContent).toBe(
        'Enter a valid email address.',
      );
      expect(screens()).toEqual(['setup-email-form']);
    });

    it('shows the server text for a refused password and stays on step 3', async () => {
      await tap();
      await runSetup(2);
      server.refuseNext(
        'PUT',
        `passwords/${USER_ID}`,
        400,
        'password_invalid',
        'This password is not allowed.',
      );
      type('setup-password', 'short');

      submit('setup-password-form');
      await vi.waitFor(() =>
        expect($('setup-password-error').hidden).toBe(false),
      );

      expect($('setup-password-error').textContent).toBe(
        'This password is not allowed.',
      );
      expect(screens()).toEqual(['setup-password-form']);
    });

    it('has one new-password field with a show-and-hide button', async () => {
      await tap();
      await runSetup(2);

      const field = $('setup-password');
      const reveal = field.parentElement.querySelector('.reveal-btn');
      expect(reveal).not.toBeNull();
      expect(reveal.getAttribute('aria-label')).toBe('Show password');
      expect(
        document.querySelectorAll('#setup-password-form input'),
      ).toHaveLength(1);

      click(reveal);
      expect(field.type).toBe('text');
      expect(reveal.getAttribute('aria-label')).toBe('Hide password');
      click(reveal);
      expect(field.type).toBe('password');
    });

    it('goes back to step 1 with a line when the grant is lost at step 2', async () => {
      await tap();
      await runSetup(1);
      server.refuseNext('POST', 'users', 403, 'forbidden', 'Access denied');

      submit('setup-email-form');
      await vi.waitFor(() => expect(visible('setup-code-form')).toBe(true));

      expect($('setup-code-error').textContent).toBe(
        'Setup stopped. Enter the setup code again.',
      );
      expect(server.calls('GET', 'sessions')).toHaveLength(2);
    });

    it('goes back to step 1 with a line when step 3 has no grant (401)', async () => {
      await tap();
      await runSetup(2);
      server.refuseNext(
        'PUT',
        `passwords/${USER_ID}`,
        401,
        'setup_required',
        'Set up first.',
      );
      type('setup-password', PASSWORD);

      submit('setup-password-form');
      await vi.waitFor(() => expect(visible('setup-code-form')).toBe(true));

      expect($('setup-code-error').textContent).toBe(
        'Setup stopped. Enter the setup code again.',
      );
    });

    it('shows the login form, with no line, when setup was finished elsewhere', async () => {
      await tap();
      await runSetup(2);
      server.state.adminExists = true;
      server.refuseNext(
        'PUT',
        `passwords/${USER_ID}`,
        403,
        'forbidden',
        'Access denied',
      );
      type('setup-password', PASSWORD);

      submit('setup-password-form');
      await vi.waitFor(() => expect(visible('login-form')).toBe(true));

      expect($('login-notice').hidden).toBe(true);
      expect($('login-email').value).toBe('');
    });

    it('shows the login form when step 1 finds setup already closed', async () => {
      await tap();
      server.state.adminExists = true;
      type('setup-code', SETUP_CODE);

      submit('setup-code-form');
      await vi.waitFor(() => expect(visible('login-form')).toBe(true));
    });

    it.each([
      ['2', 'users', 'setup-email-form', 1],
      ['3', `passwords/${USER_ID}`, 'setup-password-form', 2],
    ])(
      'goes back to step 1 on a 429 with no Retry-After at step %s, with no probe and no retry',
      async (_, path, formId, upTo) => {
        await tap();
        await runSetup(upTo);
        server.refuseNext(
          upTo === 1 ? 'POST' : 'PUT',
          path,
          429,
          'throttled',
          'Request was throttled.',
        );
        type(
          upTo === 1 ? 'setup-email' : 'setup-password',
          upTo === 1 ? EMAIL : PASSWORD,
        );

        submit(formId);
        await vi.waitFor(() => expect(visible('setup-code-form')).toBe(true));

        expect($('setup-code-error').textContent).toBe(
          'Setup stopped. Enter the setup code again.',
        );
        expect(server.calls('GET', 'sessions')).toHaveLength(1);
        expect(server.calls(upTo === 1 ? 'POST' : 'PUT', path)).toHaveLength(1);
        expect(document.getElementById('rate-limit-toast')).toBeNull();
        expect($('app-toast')).toBeNull();
      },
    );

    it('shows the wait text for a 429 with a wait at step 1', async () => {
      await tap();
      server.refuseNext(
        'POST',
        'setups',
        429,
        'throttled',
        'Request was throttled.',
        900,
      );
      type('setup-code', SETUP_CODE);

      submit('setup-code-form');
      await vi.waitFor(() => expect($('setup-code-error').hidden).toBe(false));

      expect($('setup-code-error').textContent).toBe(
        'Too many tries. Try again in about 15 minutes.',
      );
      expect(server.calls('POST', 'setups')).toHaveLength(1);
      expect(screens()).toEqual(['setup-code-form']);
    });

    it('stays on step 1 with the one-minute text for a 429 with no wait there', async () => {
      await tap();
      server.refuseNext('POST', 'setups', 429, 'throttled', 'x');
      type('setup-code', SETUP_CODE);

      submit('setup-code-form');
      await vi.waitFor(() => expect($('setup-code-error').hidden).toBe(false));

      expect($('setup-code-error').textContent).toBe(
        'Too many tries. Try again in about 1 minute.',
      );
      expect(screens()).toEqual(['setup-code-form']);
    });

    it.each([
      ['2', 'POST', 'users', 'setup-email-form', 1, 'setup-email', EMAIL],
      [
        '3',
        'PUT',
        `passwords/${USER_ID}`,
        'setup-password-form',
        2,
        'setup-password',
        PASSWORD,
      ],
    ])(
      'shows the wait text and stays on step %s for a 429 that carries a wait',
      async (_, method, path, formId, upTo, field, value) => {
        await tap();
        await runSetup(upTo);
        server.refuseNext(method, path, 429, 'throttled', 'x', 120);
        type(field, value);

        submit(formId);
        await vi.waitFor(() =>
          expect($(`${formId.replace('-form', '')}-error`).hidden).toBe(false),
        );

        expect($(`${formId.replace('-form', '')}-error`).textContent).toBe(
          'Too many tries. Try again in about 2 minutes.',
        );
        expect(screens()).toEqual([formId]);
      },
    );

    it('takes the code box back at once after a right code sets the count to 0', async () => {
      await tap();
      await runSetup(2);
      server.refuseNext('POST', 'users', 429, 'throttled', 'x');
      submit('setup-email-form');
      await vi.waitFor(() => expect(visible('setup-code-form')).toBe(true));

      await runSetup(1);

      expect(visible('setup-email-form')).toBe(true);
    });
  });

  describe('a login that ends while the window is open', () => {
    async function endedBy(status, code, detail) {
      await openLoggedIn();
      server.state.loggedIn = false;
      server.refuseNext('GET', 'frames', status, code, detail);
      click(tab('frames'));
    }

    it('shows the login form with a line after a 401 on a window call', async () => {
      await endedBy(401, 'authentication_required', 'Log in to continue.');

      await vi.waitFor(() => expect(visible('login-form')).toBe(true));

      expect($('login-notice').textContent).toBe(
        'You were logged out. Log in again.',
      );
      expect(settingsShown()).toBe(false);
      expect($('logout-btn').hidden).toBe(true);
    });

    it('does the same for a 403 forbidden on an admin route', async () => {
      await endedBy(403, 'forbidden', 'Access denied');

      await vi.waitFor(() => expect(visible('login-form')).toBe(true));
      expect($('login-notice').textContent).toBe(
        'You were logged out. Log in again.',
      );
    });

    it('shows the setup code step when the probe says no account exists', async () => {
      await openLoggedIn();
      server.state.loggedIn = false;
      server.state.adminExists = false;
      server.refuseNext('GET', 'frames', 401, 'setup_required', 'x');

      click(tab('frames'));
      await vi.waitFor(() => expect(visible('setup-code-form')).toBe(true));
    });

    it('opens on Display after the next login, whatever tab was open', async () => {
      await openLoggedIn();
      click(tab('groups'));
      await settle();
      server.state.loggedIn = false;
      server.refuseNext(
        'GET',
        'frame_groups',
        401,
        'authentication_required',
        'x',
      );
      click(tab('frames'));
      click(tab('groups'));
      await vi.waitFor(() => expect(visible('login-form')).toBe(true));

      await logIn();

      expect(tab('display').classList.contains('active')).toBe(true);
      expect(tab('groups').classList.contains('active')).toBe(false);
    });

    it('keeps no field and opens on Display after the next login', async () => {
      await openLoggedIn();
      await openAccount();
      type('password-new', 'half typed');
      server.state.loggedIn = false;
      server.refuseNext('GET', 'sessions', 401, 'authentication_required', 'x');
      click($('session-page-next'));
      click(tab('account'));
      await vi.waitFor(() => expect(visible('login-form')).toBe(true));

      expect($('password-new').value).toBe('');
      expect(rows()).toHaveLength(0);
      await logIn();

      expect(tab('display').classList.contains('active')).toBe(true);
      expect(tab('account').classList.contains('active')).toBe(false);
    });

    it('probes again on the way, once', async () => {
      await endedBy(401, 'authentication_required', 'x');
      await vi.waitFor(() => expect(visible('login-form')).toBe(true));

      expect(server.calls('GET', 'sessions')).toHaveLength(2);
    });

    it.each([
      ['a 403 csrf_failed', 403, 'csrf_failed', 'CSRF check failed.'],
      [
        'a 401 spotify_authorization_required',
        401,
        'spotify_authorization_required',
        'Authorize Spotify.',
      ],
      ['a 401 frame_not_registered', 401, 'frame_not_registered', 'x'],
    ])('is not caused by %s', async (_, status, code, detail) => {
      await endedBy(status, code, detail);
      await settle();
      await settle();

      expect(visible('login-form')).toBe(false);
      expect(settingsShown()).toBe(true);
      expect($('logout-btn').hidden).toBe(false);
    });
  });

  describe('a browser that is not approved as a frame', () => {
    const CONFIG = 'cfgdefault000001';

    it.each(['frame_not_paired', 'frame_blocked'])(
      'shows one banner for a 401 %s on the first window read and keeps the login',
      async (code) => {
        $('settings-modal').dataset.configId = CONFIG;
        server.state.loggedIn = true;
        server.refuseNext('GET', `configs/${CONFIG}`, 401, code, 'x');

        await tap();

        const banner = $('not-approved-notice');
        expect(banner.hidden).toBe(false);
        expect(banner.textContent).toBe(
          'This browser is not approved as a frame yet. Approve it in the Frames tab, then reload.',
        );
        expect($('settings-changed-notice').hidden).toBe(true);
        expect(visible('login-form')).toBe(false);
        expect(settingsShown()).toBe(true);
        expect($('logout-btn').hidden).toBe(false);
      },
    );

    it('stays until reload, and a second frame code adds no second banner', async () => {
      await openLoggedIn();
      const { fetchJsonApi } =
        await import('../../src/smplfrm/smplfrm/static/jsonApiClient.js');
      for (let i = 0; i < 2; i += 1) {
        server.refuseNext('GET', 'configs/abc', 401, 'frame_not_paired', 'x');
        await fetchJsonApi('http://localhost:8321/api/v1/configs/abc').catch(
          () => {},
        );
      }

      expect(document.querySelectorAll('#not-approved-notice')).toHaveLength(1);
      expect($('not-approved-notice').hidden).toBe(false);
    });

    it('is not shown while the window is closed', async () => {
      server.state.loggedIn = true;
      const { fetchJsonApi } =
        await import('../../src/smplfrm/smplfrm/static/jsonApiClient.js');
      server.refuseNext('GET', 'images', 401, 'frame_blocked', 'x');

      await fetchJsonApi('http://localhost:8321/api/v1/images').catch(() => {});

      expect($('not-approved-notice').hidden).toBe(true);
    });
  });

  describe('the "Settings changed elsewhere" notice', () => {
    const FRAME = 'frame00000000001';

    async function startFrameWithNewSettings() {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      let version = 'v1';
      const base = server.fetchImpl;
      global.fetch = vi.fn(async (url, options) => {
        if (new URL(url).pathname.endsWith('/frame_states')) {
          const answer = await base(url, options);
          return {
            ...answer,
            json: () =>
              Promise.resolve({
                data: [
                  {
                    type: 'frame_states',
                    id: 's',
                    attributes: { settings_version: version },
                  },
                ],
              }),
          };
        }
        return base(url, options);
      });
      window.document.body.dataset.frameId = FRAME;
      mod.initFrameLink();
      await vi.advanceTimersByTimeAsync(0);
      version = 'v2';
    }

    afterEach(() => {
      vi.useRealTimers();
    });

    it('stays hidden over the login screen and shows after the login', async () => {
      await startFrameWithNewSettings();
      click($('logo-icon'));
      await vi.advanceTimersByTimeAsync(61000);
      await vi.waitFor(() => expect(visible('login-form')).toBe(true));

      expect($('settings-changed-notice').hidden).toBe(true);

      await logIn();

      expect($('settings-changed-notice').hidden).toBe(false);
    });

    it('stays hidden over the setup screens', async () => {
      server.state.adminExists = false;
      await startFrameWithNewSettings();
      click($('logo-icon'));
      await vi.advanceTimersByTimeAsync(61000);
      await vi.waitFor(() => expect(visible('setup-code-form')).toBe(true));
      await runSetup(2);

      expect($('settings-changed-notice').hidden).toBe(true);
    });

    it('hides again when the login ends', async () => {
      server.state.loggedIn = true;
      await startFrameWithNewSettings();
      click($('logo-icon'));
      await vi.advanceTimersByTimeAsync(61000);
      await vi.waitFor(() =>
        expect($('settings-changed-notice').hidden).toBe(false),
      );

      server.state.loggedIn = false;
      click($('logout-btn'));
      await vi.waitFor(() => expect(visible('login-form')).toBe(true));

      expect($('settings-changed-notice').hidden).toBe(true);
    });
  });

  describe('the header and the Account tab', () => {
    it('puts Log out next to the close button, shown on every tab once logged in', async () => {
      await openLoggedIn();

      const controls = $('logout-btn').parentElement;
      expect(controls).toBe($('close-modal').parentElement);
      for (const name of ['display', 'frames', 'plugins', 'account', 'about']) {
        click(tab(name));
        await settle();
        expect($('logout-btn').hidden).toBe(false);
      }
    });

    it('shows no Log out on the probe, login and setup screens', async () => {
      await tap();
      expect($('logout-btn').hidden).toBe(true);

      server.state.adminExists = false;
      click($('close-modal'));
      await tap();
      expect($('logout-btn').hidden).toBe(true);

      server.refuseNext('GET', 'sessions', 503, 'server_error', 'x');
      click($('close-modal'));
      await tap();
      expect($('logout-btn').hidden).toBe(true);
    });

    it('puts the Account tab before About and hides the config picker on it', async () => {
      expect(tab('account').nextElementSibling).toBe(tab('about'));
      await openLoggedIn();

      await openAccount();

      expect($('config-picker-item').style.display).toBe('none');
    });

    it('shows the name and the group names read from the user', async () => {
      await openLoggedIn();

      await openAccount();

      expect(server.calls('GET', `users/${USER_ID}`)).toHaveLength(1);
      expect($('account-name').textContent).toBe(`Signed in as ${EMAIL}`);
      expect($('account-groups').textContent).toBe('Groups: admin');
    });

    it('loads the Account tab again when the window opens on it', async () => {
      await openLoggedIn();
      await openAccount();
      click($('close-modal'));

      click($('logo-icon'));
      await vi.waitFor(() =>
        expect(server.calls('GET', `users/${USER_ID}`)).toHaveLength(2),
      );

      expect($('account-name').textContent).toBe(`Signed in as ${EMAIL}`);
    });

    it('reads the user id from the session rows when the probe found the login', async () => {
      server.state.loggedIn = true;
      await tap();

      await openAccount();

      expect(server.calls('GET', `users/${USER_ID}`)).toHaveLength(1);
    });

    it('logs out with one POST, forgets the session and shows the login form', async () => {
      await openLoggedIn();

      click($('logout-btn'));
      await vi.waitFor(() => expect(visible('login-form')).toBe(true));

      expect(server.calls('POST', 'logout')).toHaveLength(1);
      expect($('login-notice').hidden).toBe(true);
      expect($('logout-btn').hidden).toBe(true);
      expect(settingsShown()).toBe(false);
      click($('close-modal'));
      await tap();
      expect(server.calls('GET', 'sessions')).toHaveLength(2);
    });

    it('shows the login form when the logout finds no login (401)', async () => {
      await openLoggedIn();
      server.state.loggedIn = false;

      click($('logout-btn'));
      await vi.waitFor(() => expect(visible('login-form')).toBe(true));
    });

    it('shows a toast and stays when the logout fails', async () => {
      await openLoggedIn();
      server.refuseNext('POST', 'logout', 500, 'server_error', 'Internal');

      click($('logout-btn'));
      await vi.waitFor(() => expect($('app-toast')).not.toBeNull());

      expect($('app-toast').textContent).toBe('Failed to log out.');
      expect(settingsShown()).toBe(true);
    });
  });

  describe('the sessions list', () => {
    beforeEach(() => {
      server.state.sessions = [
        OWN_SESSION,
        'Se5sAb8Cd1Ef4Gh2',
        'Se5sAb8Cd1Ef4Gh3',
      ];
    });

    it('has the columns Last seen, Created, IP and Browser', async () => {
      await openLoggedIn();

      await openAccount();

      const headers = Array.from(
        document.querySelectorAll('#session-list-view th'),
      ).map((th) => th.textContent);
      expect(headers).toEqual([
        'Last seen',
        'Created',
        'IP',
        'Browser',
        'Actions',
      ]);
      expect(rows()).toHaveLength(3);
      const first = cells(rows()[0]);
      expect(first.slice(0, 4)).toEqual([
        new Date('2026-12-20T11:00:00Z').toLocaleString(),
        new Date('2026-12-20T10:00:00Z').toLocaleString(),
        '192.168.1.1',
        AGENT,
      ]);
    });

    it('keeps the full browser text in a title, with no parsing', async () => {
      await openLoggedIn();

      await openAccount();

      const browser = rows()[0].querySelector('.session-browser');
      expect(browser.title).toBe(AGENT);
      expect(browser.textContent).toBe(AGENT);
    });

    it('pages five at a time', async () => {
      server.state.sessions = [
        OWN_SESSION,
        ...Array.from({ length: 6 }, (_, i) => `Se5sAb8Cd1Ef4Gh${i}`),
      ];
      await openLoggedIn();

      await openAccount();

      expect(rows()).toHaveLength(5);
      expect($('session-page-info').textContent).toBe('Page 1 of 2');
      expect($('session-page-prev').disabled).toBe(true);
      click($('session-page-next'));
      await vi.waitFor(() => expect(rows()).toHaveLength(2));
      expect($('session-page-info').textContent).toBe('Page 2 of 2');
    });

    it('asks first, with the safe answer focused, and sends nothing until yes', async () => {
      await openLoggedIn();
      await openAccount();

      click(rows()[1].querySelector('.session-end-btn'));

      expect($('session-end-confirm').hidden).toBe(false);
      expect($('session-end-confirm-text').textContent).toBe(
        'End this session? If it is the one you are using, you are logged out here.',
      );
      expect(document.activeElement).toBe($('session-end-confirm-no'));
      expect(server.calls('DELETE', 'sessions/Se5sAb8Cd1Ef4Gh2')).toHaveLength(
        0,
      );
    });

    it('sends nothing when the answer is keep', async () => {
      await openLoggedIn();
      await openAccount();
      const button = rows()[1].querySelector('.session-end-btn');
      click(button);

      click($('session-end-confirm-no'));

      expect($('session-end-confirm').hidden).toBe(true);
      expect(document.activeElement).toBe(button);
      expect(
        server.state.calls.filter((c) => c.method === 'DELETE'),
      ).toHaveLength(0);
    });

    it('ends the row on yes and reads the list again', async () => {
      await openLoggedIn();
      await openAccount();
      click(rows()[1].querySelector('.session-end-btn'));

      click($('session-end-confirm-yes'));
      await vi.waitFor(() => expect(rows()).toHaveLength(2));

      expect(server.calls('DELETE', 'sessions/Se5sAb8Cd1Ef4Gh2')).toHaveLength(
        1,
      );
      expect($('session-end-confirm').hidden).toBe(true);
      expect(visible('login-form')).toBe(false);
    });

    it('shows the login form when the row ended was the one in use', async () => {
      await openLoggedIn();
      await openAccount();
      click(rows()[0].querySelector('.session-end-btn'));

      click($('session-end-confirm-yes'));
      await vi.waitFor(() => expect(visible('login-form')).toBe(true));

      expect($('login-notice').textContent).toBe(
        'You were logged out. Log in again.',
      );
    });

    it('is not a session end when the row is already gone (403)', async () => {
      await openLoggedIn();
      await openAccount();
      click(rows()[1].querySelector('.session-end-btn'));
      server.state.sessions = server.state.sessions.filter(
        (id) => id !== 'Se5sAb8Cd1Ef4Gh2',
      );

      click($('session-end-confirm-yes'));
      await vi.waitFor(() => expect(rows()).toHaveLength(2));

      expect(visible('login-form')).toBe(false);
      expect(settingsShown()).toBe(true);
      expect($('app-toast')).toBeNull();
    });

    it('shows a toast and keeps the list when ending fails', async () => {
      await openLoggedIn();
      await openAccount();
      click(rows()[1].querySelector('.session-end-btn'));
      server.refuseNext(
        'DELETE',
        'sessions/Se5sAb8Cd1Ef4Gh2',
        500,
        'server_error',
        'Internal',
      );

      click($('session-end-confirm-yes'));
      await vi.waitFor(() => expect($('app-toast')).not.toBeNull());

      expect($('app-toast').textContent).toBe('Failed to end the session.');
      expect(rows()).toHaveLength(3);
    });

    it('says so when a stale token refuses the end (403 csrf_failed), and keeps the row', async () => {
      await openLoggedIn();
      await openAccount();
      click(rows()[1].querySelector('.session-end-btn'));
      server.refuseNext(
        'DELETE',
        'sessions/Se5sAb8Cd1Ef4Gh2',
        403,
        'csrf_failed',
        'CSRF check failed. Reload the page and try again.',
      );

      click($('session-end-confirm-yes'));
      await vi.waitFor(() => expect($('app-toast')).not.toBeNull());

      expect($('app-toast').textContent).toBe('Failed to end the session.');
      expect(server.state.sessions).toContain('Se5sAb8Cd1Ef4Gh2');
      expect(rows()).toHaveLength(3);
      expect(visible('login-form')).toBe(false);
      expect(server.calls('GET', 'sessions')).toHaveLength(2);
    });

    it('says so for any other 403 with a different code', async () => {
      await openLoggedIn();
      await openAccount();
      click(rows()[1].querySelector('.session-end-btn'));
      server.refuseNext(
        'DELETE',
        'sessions/Se5sAb8Cd1Ef4Gh2',
        403,
        'other',
        'No.',
      );

      click($('session-end-confirm-yes'));
      await vi.waitFor(() => expect($('app-toast')).not.toBeNull());

      expect(rows()).toHaveLength(3);
    });

    it.each([
      ['a 429', 429, 'throttled', 'Request was throttled.', 60],
      ['a 500', 500, 'server_error', 'Internal', undefined],
    ])(
      'shows the same toast for %s, with one try and no list read',
      async (_, status, code, detail, wait) => {
        await openLoggedIn();
        await openAccount();
        click(rows()[1].querySelector('.session-end-btn'));
        server.refuseNext(
          'DELETE',
          'sessions/Se5sAb8Cd1Ef4Gh2',
          status,
          code,
          detail,
          wait,
        );

        click($('session-end-confirm-yes'));
        await vi.waitFor(() => expect($('app-toast')).not.toBeNull());

        expect($('app-toast').textContent).toBe('Failed to end the session.');
        expect(
          server.calls('DELETE', 'sessions/Se5sAb8Cd1Ef4Gh2'),
        ).toHaveLength(1);
        expect(server.calls('GET', 'sessions')).toHaveLength(2);
        expect(document.getElementById('rate-limit-toast')).toBeNull();
      },
    );

    it('shows the same toast when nothing answers', async () => {
      await openLoggedIn();
      await openAccount();
      click(rows()[1].querySelector('.session-end-btn'));
      global.fetch.mockRejectedValueOnce(new TypeError('Failed to fetch'));

      click($('session-end-confirm-yes'));
      await vi.waitFor(() => expect($('app-toast')).not.toBeNull());

      expect($('app-toast').textContent).toBe('Failed to end the session.');
      expect(rows()).toHaveLength(3);
    });

    it('drops a list that arrives after the window closed, and moves no focus', async () => {
      await openLoggedIn();
      await openAccount();
      click(rows()[1].querySelector('.session-end-btn'));
      click($('session-end-confirm-yes'));
      const release = server.hold('GET', 'sessions');
      await settle();
      click($('close-modal'));
      release();
      await settle();
      await settle();

      expect(document.activeElement).not.toBe($('session-list-title'));
      expect(
        document.activeElement?.closest?.('#session-list-body'),
      ).toBeNull();
    });

    it('drops a list that arrives after another tab opened, and moves no focus', async () => {
      server.state.sessions = [
        OWN_SESSION,
        ...Array.from({ length: 6 }, (_, i) => `Se5sAb8Cd1Ef4Gh${i}`),
      ];
      await openLoggedIn();
      await openAccount();
      const release = server.hold('GET', 'sessions');
      click($('session-page-next'));
      await vi.waitFor(() =>
        expect(server.calls('GET', 'sessions')).toHaveLength(3),
      );
      click(tab('about'));
      release();
      await settle();
      await settle();

      expect($('session-page-info').textContent).toBe('Page 1 of 2');
      expect(rows()).toHaveLength(5);
      expect(document.activeElement).not.toBe($('session-list-title'));
    });

    it('puts the focus on the first End button after a session ends', async () => {
      await openLoggedIn();
      await openAccount();
      click(rows()[1].querySelector('.session-end-btn'));

      click($('session-end-confirm-yes'));
      await vi.waitFor(() => expect(rows()).toHaveLength(2));

      expect(document.activeElement).toBe(
        rows()[0].querySelector('.session-end-btn'),
      );
    });

    it('puts the focus on the Sessions heading when no row is left', async () => {
      server.state.sessions = ['Se5sAb8Cd1Ef4Gh2'];
      await openLoggedIn();
      await openAccount();
      click(rows()[0].querySelector('.session-end-btn'));

      click($('session-end-confirm-yes'));
      await vi.waitFor(() => expect(rows()).toHaveLength(0));

      expect(document.activeElement).toBe($('session-list-title'));
    });

    it('drops a list that arrives after the login ended', async () => {
      await openLoggedIn();
      const release = server.hold('GET', 'sessions');
      click(tab('account'));
      await vi.waitFor(() =>
        expect(server.calls('GET', 'sessions')).toHaveLength(2),
      );

      click($('logout-btn'));
      await vi.waitFor(() => expect(visible('login-form')).toBe(true));
      release();
      await settle();
      await settle();

      expect(rows()).toHaveLength(0);
    });

    it('drops an earlier page that arrives after a later read', async () => {
      server.state.sessions = [
        OWN_SESSION,
        ...Array.from({ length: 6 }, (_, i) => `Se5sAb8Cd1Ef4Gh${i}`),
      ];
      await openLoggedIn();
      await openAccount();
      const release = server.hold('GET', 'sessions');
      click($('session-page-next'));
      await vi.waitFor(() =>
        expect(server.calls('GET', 'sessions').length).toBeGreaterThan(2),
      );

      click($('session-page-prev'));
      await settle();
      release();
      await settle();
      await settle();

      expect($('session-page-info').textContent).toBe('Page 1 of 2');
      expect(rows()).toHaveLength(5);
    });

    it('goes back to page 1 when ending the last row empties the page', async () => {
      server.state.sessions = [
        OWN_SESSION,
        ...Array.from({ length: 5 }, (_, i) => `Se5sAb8Cd1Ef4Gh${i}`),
      ];
      await openLoggedIn();
      await openAccount();
      click($('session-page-next'));
      await vi.waitFor(() => expect(rows()).toHaveLength(1));
      click(rows()[0].querySelector('.session-end-btn'));

      click($('session-end-confirm-yes'));
      await vi.waitFor(() => expect(rows()).toHaveLength(5));

      expect($('session-page-info').textContent).toBe('Page 1 of 1');
    });
  });

  describe('changing the password', () => {
    async function openChange() {
      await openLoggedIn();
      await openAccount();
    }

    it('has one new-password field with the eye button and none on the current one', async () => {
      await openChange();

      expect(
        $('password-new').parentElement.querySelector('.reveal-btn'),
      ).not.toBeNull();
      expect(
        $('password-current').parentElement.querySelector('.reveal-btn'),
      ).toBeNull();
      expect(document.querySelectorAll('#password-form input')).toHaveLength(2);
    });

    it('sends both passwords in one PUT with the user, and clears the fields', async () => {
      await openChange();
      type('password-current', PASSWORD);
      type('password-new', 'a brand new passphrase');

      submit('password-form');
      await vi.waitFor(() => expect($('password-status').hidden).toBe(false));

      expect(server.calls('PUT', `passwords/${USER_ID}`)[0].body).toEqual({
        data: {
          type: 'passwords',
          id: USER_ID,
          attributes: {
            current_password: PASSWORD,
            new_password: 'a brand new passphrase',
          },
          relationships: { user: { data: { type: 'users', id: USER_ID } } },
        },
      });
      expect($('password-status').textContent).toBe('Password changed.');
      expect($('password-current').value).toBe('');
      expect($('password-new').value).toBe('');
      expect(settingsShown()).toBe(true);
    });

    it('reads the sessions list again after a change', async () => {
      await openChange();
      const before = server.calls('GET', 'sessions').length;
      type('password-current', PASSWORD);
      type('password-new', 'a brand new passphrase');

      submit('password-form');
      await vi.waitFor(() =>
        expect(server.calls('GET', 'sessions').length).toBe(before + 1),
      );
    });

    it('disables the button while the call runs', async () => {
      await openChange();
      const release = server.hold('PUT', `passwords/${USER_ID}`);
      type('password-current', PASSWORD);
      type('password-new', 'a brand new passphrase');

      submit('password-form');
      expect($('password-submit').disabled).toBe(true);
      release();
      await vi.waitFor(() => expect($('password-submit').disabled).toBe(false));
    });

    it('leaves no typed password behind when the window closes', async () => {
      await openChange();
      type('password-current', PASSWORD);
      type('password-new', 'half typed passphrase');
      click($('password-new').parentElement.querySelector('.reveal-btn'));
      expect($('password-new').type).toBe('text');

      click($('close-modal'));

      expect($('password-current').value).toBe('');
      expect($('password-new').value).toBe('');
      expect($('password-new').type).toBe('password');
      expect(
        $('password-new')
          .parentElement.querySelector('.reveal-btn')
          .getAttribute('aria-label'),
      ).toBe('Show password');
    });

    it('clears the form error line when the window closes', async () => {
      await openChange();
      type('password-current', 'not it');
      type('password-new', 'a brand new passphrase');
      submit('password-form');
      await vi.waitFor(() => expect($('password-error').hidden).toBe(false));

      click($('close-modal'));

      expect($('password-error').hidden).toBe(true);
      expect($('password-error').textContent).toBe('');
    });

    it('clears the form error line when the Account tab opens', async () => {
      await openChange();
      type('password-current', 'not it');
      type('password-new', 'a brand new passphrase');
      submit('password-form');
      await vi.waitFor(() => expect($('password-error').hidden).toBe(false));
      click(tab('display'));
      await settle();

      click(tab('account'));
      await vi.waitFor(() => expect($('password-error').hidden).toBe(true));
    });

    it('also clears the Password changed line when the window closes', async () => {
      await openChange();
      type('password-current', PASSWORD);
      type('password-new', 'a brand new passphrase');
      submit('password-form');
      await vi.waitFor(() => expect($('password-status').hidden).toBe(false));

      click($('close-modal'));

      expect($('password-status').hidden).toBe(true);
    });

    it('starts the form empty each time the Account tab opens', async () => {
      await openChange();
      type('password-current', PASSWORD);
      type('password-new', 'half typed passphrase');
      click($('password-new').parentElement.querySelector('.reveal-btn'));
      click(tab('display'));
      await settle();

      click(tab('account'));
      await vi.waitFor(() => expect($('password-current').value).toBe(''));

      expect($('password-new').value).toBe('');
      expect($('password-new').type).toBe('password');
    });

    it('sends nothing and says so when the account could not be read', async () => {
      await openLoggedIn();
      server.refuseNext('GET', 'sessions', 500, 'server_error', 'Internal');
      click(tab('account'));
      await vi.waitFor(() =>
        expect($('session-list-body').textContent).toContain(
          'Failed to load sessions',
        ),
      );
      type('password-current', PASSWORD);
      type('password-new', 'a brand new passphrase');

      submit('password-form');
      await vi.waitFor(() => expect($('password-error').hidden).toBe(false));

      expect($('password-error').textContent).toBe(
        'Could not load your account. Reload the tab.',
      );
      expect(
        server.state.calls.filter((c) => c.path.startsWith('passwords')),
      ).toHaveLength(0);
      expect($('password-submit').disabled).toBe(false);

      type('password-current', 'x');
      expect($('password-error').hidden).toBe(true);
    });

    it('shows the server text for a wrong current password and stays', async () => {
      await openChange();
      type('password-current', 'not it');
      type('password-new', 'a brand new passphrase');

      submit('password-form');
      await vi.waitFor(() => expect($('password-error').hidden).toBe(false));

      expect($('password-error').textContent).toBe(
        'The current password is wrong.',
      );
      expect($('password-status').hidden).toBe(true);
      expect($('password-submit').disabled).toBe(false);
      expect($('password-current').value).toBe('not it');
    });

    it('shows the wait text for a 429, after one try, and the button works again', async () => {
      await openChange();
      server.refuseNext(
        'PUT',
        `passwords/${USER_ID}`,
        429,
        'throttled',
        'x',
        900,
      );
      type('password-current', PASSWORD);
      type('password-new', 'a brand new passphrase');

      submit('password-form');
      await vi.waitFor(() => expect($('password-error').hidden).toBe(false));

      expect($('password-error').textContent).toBe(
        'Too many tries. Try again in about 15 minutes.',
      );
      expect(server.calls('PUT', `passwords/${USER_ID}`)).toHaveLength(1);
      expect($('password-submit').disabled).toBe(false);
      expect(document.getElementById('rate-limit-toast')).toBeNull();
    });

    it('reads the token again after the change, because the cookie changes', async () => {
      window.document.cookie = 'smplfrm_csrf=before';
      await openChange();
      window.document.cookie = 'smplfrm_csrf=after';

      click(rows()[0].querySelector('.session-end-btn'));
      click($('session-end-confirm-yes'));
      await vi.waitFor(() =>
        expect(server.state.calls.some((c) => c.method === 'DELETE')).toBe(
          true,
        ),
      );

      const del = server.state.calls.find((c) => c.method === 'DELETE');
      expect(del.headers['X-CSRFToken']).toBe('after');
    });
  });

  describe('the error table and other error lines', () => {
    it('keeps the old three-second line for the settings forms', async () => {
      const { showFormError } =
        await import('../../src/smplfrm/smplfrm/static/uiErrors.js');

      showFormError('Timezone is invalid');

      expect($('error-message').classList.contains('show')).toBe(true);
      expect($('login-error').hidden).toBe(true);
    });

    it('leaves the resilient fetch retry rule for every other call', async () => {
      const { MAX_RETRIES } = await import(RESILIENT_PATH);
      expect(MAX_RETRIES).toBe(3);
    });
  });
});
