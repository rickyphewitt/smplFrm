import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  _resetSessionEndHandlers,
  classifyFailure,
  noticeFailedResponse,
  onFrameNotApproved,
  onSessionEnded,
} from '../../src/smplfrm/smplfrm/static/sessionEnd.js';
import { taskPollFetch } from '../../src/smplfrm/smplfrm/static/resilientFetch.js';

const API = 'http://localhost:8321/api/v1/';

describe('classifyFailure', () => {
  it.each([
    [401, 'authentication_required', 'configs'],
    [401, 'setup_required', 'configs'],
    [403, 'forbidden', 'configs'],
    [403, 'forbidden', 'frames/abc'],
    [403, 'forbidden', 'tasks'],
  ])('%i %s on %s ends the session', (status, code, route) => {
    expect(classifyFailure(status, code, `${API}${route}`)).toBe(
      'session-ended',
    );
  });

  it.each([
    [401, 'frame_not_paired'],
    [401, 'frame_blocked'],
  ])('%i %s says the frame is not approved', (status, code) => {
    expect(classifyFailure(status, code, `${API}configs/abc`)).toBe(
      'frame-not-approved',
    );
  });

  it.each([
    [401, 'frame_not_registered', 'images'],
    [401, 'spotify_authorization_required', 'plugins/spotify/status'],
    [401, 'invalid_credentials', 'login'],
    [403, 'csrf_failed', 'configs'],
    [403, 'forbidden', 'sessions/abc'],
    [403, 'forbidden', 'users/abc'],
    [403, 'forbidden', 'passwords/abc'],
    [403, 'forbidden', 'setups'],
    [403, 'forbidden', 'login'],
    [400, 'validation_error', 'configs'],
    [404, 'not_found', 'configs'],
    [429, 'throttled', 'configs'],
    [500, 'server_error', 'configs'],
  ])('%i %s on %s changes nothing', (status, code, route) => {
    expect(classifyFailure(status, code, `${API}${route}`)).toBeNull();
  });

  it('reads the route from a URL with a query', () => {
    expect(
      classifyFailure(403, 'forbidden', `${API}sessions?page[number]=2`),
    ).toBeNull();
  });
});

describe('the handlers', () => {
  afterEach(() => {
    _resetSessionEndHandlers();
    vi.unstubAllGlobals();
  });

  it('reads the code from a copy, so the caller can still read the body', async () => {
    const ended = vi.fn();
    onSessionEnded(ended);
    const response = new Response(
      JSON.stringify({ errors: [{ code: 'authentication_required' }] }),
      { status: 401 },
    );

    await noticeFailedResponse(response, `${API}tasks/abc`);

    expect(ended).toHaveBeenCalledTimes(1);
    expect((await response.json()).errors[0].code).toBe(
      'authentication_required',
    );
  });

  it('ignores a body that is not JSON', async () => {
    const ended = vi.fn();
    onSessionEnded(ended);

    await noticeFailedResponse(
      new Response('<html>', { status: 403 }),
      `${API}tasks/abc`,
    );

    expect(ended).not.toHaveBeenCalled();
  });

  it('is told by the task poll about a 401 and a 403', async () => {
    const ended = vi.fn();
    const notApproved = vi.fn();
    onSessionEnded(ended);
    onFrameNotApproved(notApproved);
    const answers = [
      [401, 'authentication_required'],
      [403, 'forbidden'],
      [401, 'frame_blocked'],
      [403, 'csrf_failed'],
    ];
    vi.stubGlobal(
      'fetch',
      vi.fn(() => {
        const [status, code] = answers.shift();
        return Promise.resolve(
          new Response(JSON.stringify({ errors: [{ code }] }), { status }),
        );
      }),
    );

    for (let i = 0; i < 4; i += 1) {
      await taskPollFetch(`${API}tasks/abc`);
    }

    expect(ended).toHaveBeenCalledTimes(2);
    expect(notApproved).toHaveBeenCalledTimes(1);
  });
});
