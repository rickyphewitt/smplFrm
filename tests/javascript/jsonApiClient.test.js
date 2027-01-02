import { afterEach, describe, it, expect, vi } from 'vitest';

import {
  JsonApiError,
  buildResourceDocument,
  fetchJsonApi,
} from '../../src/smplfrm/smplfrm/static/jsonApiClient.js';
import {
  _resetSessionEndHandlers,
  onFrameNotApproved,
  onSessionEnded,
} from '../../src/smplfrm/smplfrm/static/sessionEnd.js';

describe('buildResourceDocument', () => {
  it('builds a create document without id or relationships', () => {
    expect(buildResourceDocument('widgets', null, { name: 'a' })).toEqual({
      data: { type: 'widgets', attributes: { name: 'a' } },
    });
  });

  it('adds the id for an update', () => {
    expect(buildResourceDocument('widgets', 'w1', { name: 'a' })).toEqual({
      data: { type: 'widgets', id: 'w1', attributes: { name: 'a' } },
    });
  });

  it('adds relationships when given', () => {
    const relationships = {
      owner: { data: { type: 'owners', id: 'o1' } },
    };

    expect(buildResourceDocument('widgets', 'w1', {}, relationships)).toEqual({
      data: {
        type: 'widgets',
        id: 'w1',
        attributes: {},
        relationships,
      },
    });
  });
});

describe('fetchJsonApi failures', () => {
  function answer(status, body, headers = {}) {
    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        Promise.resolve(
          new Response(JSON.stringify(body), {
            status,
            headers: { 'Content-Type': 'application/vnd.api+json', ...headers },
          }),
        ),
      ),
    );
  }
  const errorDoc = (status, code) => ({
    errors: [{ status: String(status), code, detail: 'Detail' }],
  });

  afterEach(() => {
    _resetSessionEndHandlers();
    vi.unstubAllGlobals();
  });

  it('carries Retry-After seconds on the error', async () => {
    answer(429, errorDoc(429, 'throttled'), { 'Retry-After': '900' });

    const error = await fetchJsonApi('/api/v1/login', {
      method: 'POST',
      retry: false,
    }).catch((e) => e);

    expect(error).toBeInstanceOf(JsonApiError);
    expect(error.retryAfter).toBe(900);
  });

  it('has no retryAfter when the answer sends none', async () => {
    answer(429, errorDoc(429, 'throttled'));

    const error = await fetchJsonApi('/api/v1/login', {
      method: 'POST',
      retry: false,
    }).catch((e) => e);

    expect(error.retryAfter).toBeNull();
  });

  it('makes one try and no retry when asked', async () => {
    answer(429, errorDoc(429, 'throttled'), { 'Retry-After': '1' });

    await fetchJsonApi('/api/v1/login', { method: 'POST', retry: false }).catch(
      () => {},
    );

    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it('tells the session-end handler about a 401 authentication_required', async () => {
    const ended = vi.fn();
    onSessionEnded(ended);
    answer(401, errorDoc(401, 'authentication_required'));

    await fetchJsonApi('/api/v1/configs').catch(() => {});

    expect(ended).toHaveBeenCalledTimes(1);
  });

  it('tells the frame handler about a 401 frame_not_paired, not the session one', async () => {
    const ended = vi.fn();
    const notApproved = vi.fn();
    onSessionEnded(ended);
    onFrameNotApproved(notApproved);
    answer(401, errorDoc(401, 'frame_not_paired'));

    await fetchJsonApi('/api/v1/configs/abc').catch(() => {});

    expect(notApproved).toHaveBeenCalledTimes(1);
    expect(ended).not.toHaveBeenCalled();
  });

  it('tells no handler about a success', async () => {
    const ended = vi.fn();
    onSessionEnded(ended);
    answer(200, { data: [] });

    await fetchJsonApi('/api/v1/configs');

    expect(ended).not.toHaveBeenCalled();
  });
});
