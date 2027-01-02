/**
 * Login, first-run setup, log out and the Account tab of the settings window.
 *
 * The window makes no admin call until a session exists. Each tap on the
 * settings icon calls `ensureSignedIn`. While the page holds no session it
 * reads `GET /sessions` once (the probe) and shows what the answer says:
 * 200 the settings, 401 `authentication_required` the login form, 401
 * `setup_required` the setup steps (code, email, password; setup never logs
 * in), anything else one line and a Try again button.
 *
 * While one of these screens shows, the settings panels carry the `hidden`
 * attribute so the focus trap and a screen reader skip them. The page keeps
 * the session only in a variable; the cookie is the real login. The email
 * typed in setup step 2 is also only in a variable, for the login form that
 * follows, and is never stored.
 *
 * The login, the setup calls, the password change and the probe make one try: a 429 shows on the
 * form, with no rate-limit toast.
 */

import {
  buildResourceDocument,
  fetchJsonApi,
  unwrapResource,
  unwrapResourceList,
} from './jsonApiClient.js';
import {
  clearFormError,
  clearViewPlaceholder,
  reportError,
  showFormError,
  showViewPlaceholder,
} from './uiErrors.js';
import { onFrameNotApproved, onSessionEnded } from './sessionEnd.js';

export const SETUP_STOPPED_TEXT = 'Setup stopped. Enter the setup code again.';
export const LOGGED_OUT_TEXT = 'You were logged out. Log in again.';
export const ACCOUNT_CREATED_TEXT = 'Account created. Log in.';
const PASSWORD_CHANGED_TEXT = 'Password changed.';
const FAILED_END_TEXT = 'Failed to end the session.';

/** The login and setup screens, by element id. */
const SCREENS = [
  'auth-probe',
  'login-form',
  'setup-code-form',
  'setup-email-form',
  'setup-password-form',
];

/** Parts of the window that only show once a session exists. */
const SETTINGS_PANELS =
  '.modal-tabs, #config-picker-item, .tab-content, .modal-actions';

/** Builds the eye button that shows and hides a password field. */
export function buildRevealButton(input) {
  const reveal = document.createElement('button');
  reveal.type = 'button';
  reveal.className = 'reveal-btn';
  const icon = document.createElement('i');
  icon.className = 'iconoir-eye';
  reveal.replaceChildren(icon);
  reveal.setAttribute('aria-label', 'Show password');
  reveal.addEventListener('click', () => {
    const nowVisible = input.type === 'password';
    input.type = nowVisible ? 'text' : 'password';
    reveal.setAttribute(
      'aria-label',
      nowVisible ? 'Hide password' : 'Show password',
    );
  });
  return reveal;
}

/**
 * Wires the login and setup screens, the Log out button and the Account tab
 * into the window.
 *
 * @param {object} options
 * @param {HTMLElement} options.modal - The settings window
 * @param {(endpoint: string) => string} options.buildApiUrl
 * @param {() => Promise<void>} options.onSignedIn - Called when a login
 *   finds a session: the window loads its settings as on a fresh tap
 * @param {() => void} options.onSessionChange - Called when the page gains
 *   or loses its session
 * @returns {{ ensureSignedIn: () => Promise<boolean>, hasSession: () => boolean,
 *   loadAccount: () => Promise<void> }}
 */
export function initSettingsAccess({
  modal,
  buildApiUrl,
  onSignedIn,
  onSessionChange,
}) {
  const byId = (id) => document.getElementById(id);
  const windowIsOpen = () => modal.classList.contains('open');

  /**
   * The login the page holds, or null. `id` is the session the login answered
   * with; `userId` is read from the sessions list when the Account tab opens.
   */
  let session = null;
  let probeToken = 0;
  let lastProbeOptions = {};
  let setupUserId = null;
  let setupEmail = '';
  let sessionPage = 1;
  let sessionsToken = 0;
  let sessionToEnd = null;
  let sessionEndTrigger = null;

  const panel = byId('auth-panel');
  const logoutBtn = byId('logout-btn');
  const probeError = byId('auth-probe-error');
  const retryBtn = byId('auth-retry');
  const loginNotice = byId('login-notice');
  const loginEmail = byId('login-email');
  const loginPassword = byId('login-password');
  /** The form, error line and submit button of a screen named by its prefix. */
  const screen = (name) => ({
    form: byId(`${name}-form`),
    error: byId(`${name}-error`),
    submit: byId(`${name}-submit`),
    input: byId(name),
  });
  const login = screen('login');
  const setupCode = screen('setup-code');
  const setupMail = screen('setup-email');
  const setupPass = screen('setup-password');
  const change = screen('password');
  change.current = byId('password-current');
  change.input = byId('password-new');
  change.status = byId('password-status');

  const send = (endpoint, method, type, id, attributes, relationships) =>
    fetchJsonApi(buildApiUrl(endpoint), {
      method,
      retry: false,
      body: JSON.stringify(
        buildResourceDocument(type, id, attributes, relationships),
      ),
    });

  /** Shows one login or setup screen in place of the settings; null shows the settings. */
  function showScreen(id) {
    const locked = id !== null;
    panel.hidden = !locked;
    SCREENS.forEach((name) => (byId(name).hidden = name !== id));
    modal.querySelectorAll(SETTINGS_PANELS).forEach((element) => {
      element.hidden = locked;
    });
    logoutBtn.hidden = locked || session === null;
    if (locked) clearAccountView();
    if (locked && windowIsOpen()) {
      byId(id).querySelector('input')?.focus();
    }
  }

  /** Empties the Account tab, so nothing of it is kept after a lock. */
  function clearAccountView() {
    byId('account-name').textContent = '';
    byId('account-groups').textContent = '';
    byId('session-list-body').replaceChildren();
    hideEndConfirm();
    viewChanged();
    clearPasswordForm();
  }

  /** A sessions list read that is still running no longer belongs to the view. */
  function viewChanged() {
    sessionsToken += 1;
  }

  /**
   * Empties the change-password form and hides the new password again, so a
   * half-typed password is not left for the next person at the screen.
   */
  function clearPasswordForm() {
    change.current.value = '';
    change.input.value = '';
    if (change.input.type === 'text') {
      change.input.parentElement.querySelector('.reveal-btn').click();
    }
    change.status.hidden = true;
    clearFormError(change.error);
  }

  function setSession(value) {
    session = value;
    onSessionChange();
  }

  const userIdOf = (row) => row?.relationships?.user?.data?.id ?? null;

  /** The login form, with an optional line above the fields. */
  function showLogin({ notice = '', email = '' } = {}) {
    loginNotice.textContent = notice;
    loginNotice.hidden = notice === '';
    loginEmail.value = email;
    loginPassword.value = '';
    clearFormError(login.error);
    showScreen('login-form');
    if (email !== '' && windowIsOpen()) loginPassword.focus();
  }

  /** Setup step 1, with an optional line on its error line. */
  function showSetupCode(line = '') {
    setupUserId = null;
    setupEmail = '';
    setupCode.input.value = '';
    clearFormError(setupCode.error);
    if (line !== '') showFormError(line, { region: setupCode.error });
    showScreen('setup-code-form');
  }

  /** Setup step 2 or 3, starting with an empty field. */
  function showSetupStep(step) {
    step.input.value = '';
    clearFormError(step.error);
    showScreen(step.form.id);
  }

  /** The probe screen shows a spinner that is built only while it loads. */
  function showProbeSpinner(on) {
    const probeScreen = byId('auth-probe');
    probeScreen.querySelectorAll('.spinner').forEach((node) => node.remove());
    if (on) {
      const spinner = document.createElement('div');
      spinner.className = 'spinner';
      probeScreen.prepend(spinner);
    }
  }

  function showProbeFailure(error) {
    probeError.hidden = false;
    clearViewPlaceholder(probeError);
    reportError(error, {
      channel: 'view',
      target: probeError,
      fallback: 'Could not reach the server.',
      oneTry: true,
    });
    if (windowIsOpen()) retryBtn.focus();
  }

  /**
   * Reads who the caller is and shows the matching screen.
   *
   * @param {{ loginNotice?: string, setupNotice?: string }} [options] -
   *   a line for the login form, or for setup step 1
   * @returns {Promise<boolean>} true when a session exists
   */
  async function probe(options = {}) {
    lastProbeOptions = options;
    const token = ++probeToken;
    showScreen('auth-probe');
    showProbeSpinner(true);
    probeError.hidden = true;
    try {
      await fetchJsonApi(buildApiUrl('sessions'), { retry: false });
      if (token !== probeToken) return false;
      showProbeSpinner(false);
      setSession({ id: null, userId: null });
      showScreen(null);
      return true;
    } catch (error) {
      if (token !== probeToken) return false;
      showProbeSpinner(false);
      const code = error?.errors?.[0]?.code;
      if (error?.status === 401 && code === 'setup_required') {
        showSetupCode(options.setupNotice);
      } else if (error?.status === 401 && code === 'authentication_required') {
        showLogin({ notice: options.loginNotice });
      } else {
        showProbeFailure(error);
      }
      return false;
    }
  }

  /**
   * The login ended while the page held it: forget it and ask again. When
   * the probe finds a session after all, the settings stay as they are.
   */
  function sessionEnded() {
    if (session === null) return;
    setSession(null);
    if (windowIsOpen()) probe({ loginNotice: LOGGED_OUT_TEXT });
  }

  /**
   * A setup call failed. A lost grant or a closed setup sends the page back
   * to the probe; a setup call limit (a 429 with no wait) sends it to step 1;
   * every other failure shows on the step's own line.
   */
  async function setupFailed(error, step, fallback) {
    const code = error?.errors?.[0]?.code;
    if (
      step !== setupCode &&
      error?.status === 429 &&
      error.retryAfter === null
    ) {
      showSetupCode(SETUP_STOPPED_TEXT);
    } else if (
      error?.status === 401 ||
      (error?.status === 403 && code === 'forbidden')
    ) {
      await probe({ setupNotice: SETUP_STOPPED_TEXT });
    } else {
      reportError(error, {
        channel: 'form',
        region: step.error,
        fallback,
        oneTry: true,
      });
    }
  }

  async function loadUser() {
    const summary = byId('account-summary');
    clearViewPlaceholder(summary);
    if (!session?.userId) {
      showViewPlaceholder(summary, 'Failed to load your account');
      return;
    }
    try {
      const doc = await fetchJsonApi(
        buildApiUrl(`users/${encodeURIComponent(session.userId)}`),
      );
      const { username, groups = [] } = unwrapResource(doc).attributes;
      byId('account-name').textContent = `Signed in as ${username}`;
      byId('account-groups').textContent =
        `Groups: ${groups.length > 0 ? groups.join(', ') : 'none'}`;
    } catch (error) {
      if (error?.status === 401) return;
      reportError(error, {
        channel: 'view',
        target: summary,
        fallback: 'Failed to load your account',
      });
    }
  }

  function buildSessionRow(resource) {
    const { created, last_seen, user_agent, ip } = resource.attributes || {};
    const when = (value) =>
      value ? new Date(value).toLocaleString() : '\u2014';
    const cell = (value) => {
      const td = document.createElement('td');
      td.textContent = value || '\u2014';
      return td;
    };
    const browser = cell(user_agent);
    browser.className = 'session-browser';
    browser.title = user_agent || '';
    const end = document.createElement('button');
    end.type = 'button';
    end.className = 'btn btn-secondary btn-sm session-end-btn';
    end.textContent = 'End';
    end.setAttribute(
      'aria-label',
      `End the session last seen ${when(last_seen)}`,
    );
    end.addEventListener('click', () => askEndSession(resource.id, end));
    const actions = document.createElement('td');
    actions.append(end);
    const row = document.createElement('tr');
    row.append(
      cell(when(last_seen)),
      cell(when(created)),
      cell(ip),
      browser,
      actions,
    );
    return row;
  }

  /**
   * Reads one page of the sessions list and shows it. An answer that arrives
   * after a newer read, or after the list was emptied, is dropped.
   *
   * @returns {Promise<boolean>} true when this call drew the list
   */
  async function loadSessions(page = 1) {
    sessionPage = page;
    const token = (sessionsToken += 1);
    hideEndConfirm();
    const listBody = byId('session-list-body');
    byId('session-page-prev').disabled = true;
    byId('session-page-next').disabled = true;
    try {
      const { resources, meta, links } = unwrapResourceList(
        await fetchJsonApi(buildApiUrl(`sessions?page[number]=${page}`)),
      );
      if (token !== sessionsToken) return false;
      if (session && !session.userId) session.userId = userIdOf(resources[0]);
      listBody.replaceChildren(...resources.map(buildSessionRow));
      byId('session-page-info').textContent =
        `Page ${page} of ${meta.pagination?.pages || 1}`;
      byId('session-page-prev').disabled = !links.prev;
      byId('session-page-next').disabled = !links.next;
      return true;
    } catch (error) {
      if (token !== sessionsToken || error?.status === 401) return false;
      // Ending the last row of the last page leaves that page empty.
      if (error?.status === 404 && page > 1) return loadSessions(1);
      byId('session-page-prev').disabled = page <= 1;
      reportError(error, {
        channel: 'view',
        target: listBody,
        fallback: 'Failed to load sessions',
        colspan: 5,
      });
      return false;
    }
  }

  function hideEndConfirm() {
    sessionToEnd = null;
    sessionEndTrigger = null;
    byId('session-end-confirm').hidden = true;
  }

  /** Asks before a session ends; nothing is sent until the person agrees. */
  function askEndSession(id, trigger) {
    sessionToEnd = id;
    sessionEndTrigger = trigger;
    byId('session-end-confirm').hidden = false;
    // The safe answer has focus, so Enter alone cannot end a session.
    byId('session-end-confirm-no').focus();
  }

  async function endSession() {
    const id = sessionToEnd;
    hideEndConfirm();
    if (id === null) return;
    try {
      await fetchJsonApi(buildApiUrl(`sessions/${encodeURIComponent(id)}`), {
        method: 'DELETE',
        retry: false,
      });
    } catch (error) {
      if (error?.status === 401) return;
      // Only a 403 `forbidden` means the row is already gone; the list read
      // below shows that. Any other failure (a stale token, a 429, a server
      // fault, no answer) leaves the session alive, so it is said, in one
      // fixed text.
      const gone =
        error?.status === 403 && error.errors?.[0]?.code === 'forbidden';
      if (!gone) {
        reportError(error, {
          channel: 'action',
          message: FAILED_END_TEXT,
          oneTry: true,
        });
        return;
      }
    }
    // A 401 on this read means the session that just ended was this one.
    if (!(await loadSessions(sessionPage))) return;
    // The confirm box held the focus; put it back inside the list.
    (
      byId('session-list-body').querySelector('button') ??
      byId('session-list-title')
    ).focus();
  }

  /**
   * Submits a form with its button off, so a second press cannot start a
   * second call, and its error line cleared. `work` returns what to do next.
   */
  function onSubmit(step, work) {
    step.form.addEventListener('submit', async (event) => {
      event.preventDefault();
      clearFormError(step.error);
      step.submit.disabled = true;
      try {
        await work();
      } finally {
        step.submit.disabled = false;
      }
    });
    step.form.addEventListener('input', () => clearFormError(step.error));
  }

  onSubmit(login, async () => {
    try {
      const doc = await send('login', 'POST', 'sessions', null, {
        username: loginEmail.value,
        password: loginPassword.value,
      });
      setSession({ id: unwrapResource(doc).id, userId: null });
    } catch (error) {
      reportError(error, {
        channel: 'form',
        region: login.error,
        fallback: 'Could not log in. Try again.',
        oneTry: true,
      });
      return;
    }
    loginEmail.value = '';
    loginPassword.value = '';
    loginNotice.hidden = true;
    showScreen(null);
    await onSignedIn();
  });

  onSubmit(setupCode, async () => {
    try {
      await send('setups', 'POST', 'setups', null, {
        setup_code: setupCode.input.value,
      });
    } catch (error) {
      await setupFailed(error, setupCode, 'Could not check the setup code.');
      return;
    }
    showSetupStep(setupMail);
  });

  onSubmit(setupMail, async () => {
    const email = setupMail.input.value;
    try {
      const doc = await send('users', 'POST', 'users', null, {
        username: email,
      });
      setupUserId = unwrapResource(doc).id;
    } catch (error) {
      await setupFailed(error, setupMail, 'Could not save the email address.');
      return;
    }
    setupEmail = email;
    showSetupStep(setupPass);
  });

  onSubmit(setupPass, async () => {
    try {
      await send(
        `passwords/${encodeURIComponent(setupUserId)}`,
        'PUT',
        'passwords',
        setupUserId,
        { new_password: setupPass.input.value },
        { user: { data: { type: 'users', id: setupUserId } } },
      );
    } catch (error) {
      await setupFailed(error, setupPass, 'Could not save the password.');
      return;
    }
    setupPass.input.value = '';
    const email = setupEmail;
    setupEmail = '';
    setupUserId = null;
    showLogin({ notice: ACCOUNT_CREATED_TEXT, email });
  });

  onSubmit(change, async () => {
    change.status.hidden = true;
    if (!session?.userId) {
      showFormError('Could not load your account. Reload the tab.', {
        region: change.error,
      });
      return;
    }
    try {
      await send(
        `passwords/${encodeURIComponent(session.userId)}`,
        'PUT',
        'passwords',
        session.userId,
        {
          current_password: change.current.value,
          new_password: change.input.value,
        },
        { user: { data: { type: 'users', id: session.userId } } },
      );
    } catch (error) {
      if (error?.status === 401) return;
      reportError(error, {
        channel: 'form',
        region: change.error,
        fallback: 'Could not change the password.',
        oneTry: true,
      });
      return;
    }
    change.current.value = '';
    change.input.value = '';
    change.status.textContent = PASSWORD_CHANGED_TEXT;
    change.status.hidden = false;
    // Every other session of this user ended with the change.
    await loadSessions(1);
  });

  [setupPass.input, change.input].forEach((input) =>
    input.parentElement.appendChild(buildRevealButton(input)),
  );
  byId('session-end-confirm-yes').addEventListener('click', endSession);
  byId('session-end-confirm-no').addEventListener('click', () => {
    const trigger = sessionEndTrigger;
    hideEndConfirm();
    trigger?.focus();
  });
  byId('session-page-prev').addEventListener('click', () =>
    loadSessions(sessionPage - 1),
  );
  byId('session-page-next').addEventListener('click', () =>
    loadSessions(sessionPage + 1),
  );
  retryBtn.addEventListener('click', async () => {
    if (await probe(lastProbeOptions)) await onSignedIn();
  });
  logoutBtn.addEventListener('click', async () => {
    try {
      await fetchJsonApi(buildApiUrl('logout'), { method: 'POST' });
    } catch (error) {
      // A 401 means the login was already gone, and the session end check
      // has shown the login form.
      if (error?.status !== 401) {
        reportError(error, {
          channel: 'action',
          fallback: 'Failed to log out.',
        });
      }
      return;
    }
    setSession(null);
    showLogin();
  });
  onSessionEnded(sessionEnded);
  onFrameNotApproved(() => {
    if (windowIsOpen()) byId('not-approved-notice').hidden = false;
  });

  return {
    hasSession: () => session !== null,
    /** Called when the window closes: nothing typed stays in the form. */
    windowClosed() {
      viewChanged();
      clearPasswordForm();
    },
    /** Called when another tab opens: a sessions list still on its way is dropped. */
    viewChanged,
    /** Called on each tap: one probe while no session, none with one. */
    async ensureSignedIn() {
      return session !== null || probe();
    },
    /** Reads the Account tab: the sessions list, then the user. */
    async loadAccount() {
      if (session === null) return;
      clearPasswordForm();
      await loadSessions(1);
      await loadUser();
    },
  };
}
