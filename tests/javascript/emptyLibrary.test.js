/**
 * Tests for the setup cards the frame shows when there is no photo to show:
 * one for an empty library, one for an active filter that matches nothing.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

function jsonApiResponse(body) {
  return {
    status: 200,
    ok: true,
    headers: { get: () => 'application/vnd.api+json' },
    json: () => Promise.resolve(body),
  };
}

function imagesPage(images, libraryCount) {
  return jsonApiResponse({
    data: images.map((id) => ({
      type: 'images',
      id,
      attributes: { name: `${id}.jpg` },
    })),
    links: {},
    meta: {
      pagination: { count: images.length, pages: 1, page: 1 },
      library_count: libraryCount,
    },
  });
}

function activeFilters(names) {
  return jsonApiResponse({
    data: names.map((name, index) => ({
      type: 'library_filters',
      id: `filter-${index}`,
      attributes: { name, is_active: true },
    })),
    links: {},
    meta: { pagination: { count: names.length, pages: 1, page: 1 } },
  });
}

describe('Setup cards', () => {
  let getNextImage;
  let middle;
  let emptyCard;
  let filterCard;

  beforeEach(async () => {
    vi.resetModules();
    global.fetch = vi.fn();
    global.console.error = vi.fn();
    global.console.debug = vi.fn();

    window.SMPL_CONFIG = {
      host: 'http://localhost',
      port: 8321,
      refreshInterval: 30000,
    };

    document.body.innerHTML = `
      <div id="progress-bar"></div>
      <div id="middle-section">
        <img class="splash-logo" alt="smplFrm">
        <div id="setup-card-empty" class="setup-card" hidden></div>
        <div id="setup-card-filter" class="setup-card" hidden>
          <p id="setup-card-filter-line"></p>
          <ol><li id="setup-card-filter-step"></li><li>Or add photos</li></ol>
        </div>
      </div>
      <div id="image-container"></div>
    `;
    middle = document.getElementById('middle-section');
    emptyCard = document.getElementById('setup-card-empty');
    filterCard = document.getElementById('setup-card-filter');

    const module = await import('../../src/smplfrm/smplfrm/static/main.js');
    getNextImage = module.getNextImage;
  });

  it('shows the empty-library card when the library has no photos', async () => {
    global.fetch.mockResolvedValueOnce(imagesPage([], 0));

    expect(await getNextImage()).toBeNull();

    expect(emptyCard.hidden).toBe(false);
    expect(filterCard.hidden).toBe(true);
    expect(middle.classList.contains('has-setup-card')).toBe(true);
    // An empty library needs no filter lookup.
    expect(global.fetch).toHaveBeenCalledTimes(1);
  });

  it('shows the filter card with the active filter name', async () => {
    global.fetch
      .mockResolvedValueOnce(imagesPage([], 4))
      .mockResolvedValueOnce(activeFilters(['Beach']));

    expect(await getNextImage()).toBeNull();

    expect(global.fetch.mock.calls[1][0]).toBe(
      'http://localhost:8321/api/v1/library_filters?filter[is_active]=true',
    );
    expect(filterCard.hidden).toBe(false);
    expect(emptyCard.hidden).toBe(true);
    expect(document.getElementById('setup-card-filter-line').textContent).toBe(
      'Active filter: Beach',
    );
    expect(document.getElementById('setup-card-filter-step').textContent).toBe(
      'Settings → Filters → edit or turn off Beach',
    );
  });

  it('renders the filter name as text, never as markup', async () => {
    global.fetch
      .mockResolvedValueOnce(imagesPage([], 4))
      .mockResolvedValueOnce(activeFilters(['<img src=x onerror=alert(1)>']));

    await getNextImage();

    const line = document.getElementById('setup-card-filter-line');
    expect(line.querySelector('img')).toBeNull();
    expect(line.textContent).toBe(
      'Active filter: <img src=x onerror=alert(1)>',
    );
  });

  it('says to turn off Filtering when no filter is active', async () => {
    global.fetch
      .mockResolvedValueOnce(imagesPage([], 4))
      .mockResolvedValueOnce(activeFilters([]));

    await getNextImage();

    expect(filterCard.hidden).toBe(false);
    expect(document.getElementById('setup-card-filter-line').textContent).toBe(
      'Active filter: none',
    );
    expect(document.getElementById('setup-card-filter-step').textContent).toBe(
      'Settings → Filters → turn off Filtering',
    );
  });

  it('leaves the filter card hidden when the first filter lookup fails', async () => {
    global.fetch
      .mockResolvedValueOnce(imagesPage([], 4))
      .mockRejectedValue(new Error('Network error'));

    expect(await getNextImage()).toBeNull();

    expect(filterCard.hidden).toBe(true);
    expect(emptyCard.hidden).toBe(true);
    expect(middle.classList.contains('has-setup-card')).toBe(false);
  });

  it('keeps the last filter text when a later lookup fails', async () => {
    global.fetch
      .mockResolvedValueOnce(imagesPage([], 4))
      .mockResolvedValueOnce(activeFilters(['Beach']));
    await getNextImage();

    global.fetch
      .mockResolvedValueOnce(imagesPage([], 4))
      .mockRejectedValue(new Error('Network error'));
    await getNextImage();

    expect(filterCard.hidden).toBe(false);
    expect(document.getElementById('setup-card-filter-line').textContent).toBe(
      'Active filter: Beach',
    );
  });

  it('hides the cards once photos appear, with no page reload', async () => {
    global.fetch
      .mockResolvedValueOnce(imagesPage([], 0))
      .mockResolvedValueOnce(imagesPage(['img-1'], 1))
      .mockResolvedValueOnce({ status: 201, ok: true });

    expect(await getNextImage()).toBeNull();
    expect(emptyCard.hidden).toBe(false);

    const next = await getNextImage();

    expect(next.id).toBe('img-1');
    expect(emptyCard.hidden).toBe(true);
    expect(filterCard.hidden).toBe(true);
    expect(middle.classList.contains('has-setup-card')).toBe(false);
  });

  it('keeps the cards as they are when the request fails', async () => {
    global.fetch.mockRejectedValueOnce(new Error('Network error'));

    expect(await getNextImage()).toBeNull();

    expect(emptyCard.hidden).toBe(true);
    expect(filterCard.hidden).toBe(true);
  });
});
