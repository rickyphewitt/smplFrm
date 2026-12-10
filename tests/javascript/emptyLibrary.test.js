/**
 * Tests for the setup cards the frame shows when there is no photo to show.
 * The filtering switch picks the card: off shows the empty-library card, on
 * shows the filter card, which also covers an empty folder.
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

function imagesPage(images) {
  return jsonApiResponse({
    data: images.map((id) => ({
      type: 'images',
      id,
      attributes: { name: `${id}.jpg` },
    })),
    links: {},
    meta: {
      pagination: { count: images.length, pages: 1, page: 1 },
    },
  });
}

function filterSettings(enabled) {
  return jsonApiResponse({
    data: [
      {
        type: 'library_filter_settings',
        id: 'settings-1',
        attributes: { enabled },
      },
    ],
    links: {},
    meta: { pagination: { count: 1, pages: 1, page: 1 } },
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

  it('shows the empty-library card when filtering is off', async () => {
    global.fetch
      .mockResolvedValueOnce(imagesPage([]))
      .mockResolvedValueOnce(filterSettings(false));

    expect(await getNextImage()).toBeNull();

    expect(global.fetch.mock.calls[1][0]).toBe(
      'http://localhost:8321/api/v1/library_filter_settings',
    );
    expect(emptyCard.hidden).toBe(false);
    expect(filterCard.hidden).toBe(true);
    expect(middle.classList.contains('has-setup-card')).toBe(true);
    // Filtering off needs no active-filter lookup.
    expect(global.fetch).toHaveBeenCalledTimes(2);
  });

  it('shows the filter card with the active filter name when filtering is on', async () => {
    global.fetch
      .mockResolvedValueOnce(imagesPage([]))
      .mockResolvedValueOnce(filterSettings(true))
      .mockResolvedValueOnce(activeFilters(['Beach']));

    expect(await getNextImage()).toBeNull();

    expect(global.fetch.mock.calls[2][0]).toBe(
      'http://localhost:8321/api/v1/library_filters?filter[is_active]=true',
    );
    expect(filterCard.hidden).toBe(false);
    expect(emptyCard.hidden).toBe(true);
    expect(middle.classList.contains('has-setup-card')).toBe(true);
    expect(document.getElementById('setup-card-filter-line').textContent).toBe(
      'Active filter: Beach',
    );
    expect(document.getElementById('setup-card-filter-step').textContent).toBe(
      'Settings → Filters → edit or turn off Beach',
    );
  });

  it('renders the filter name as text, never as markup', async () => {
    global.fetch
      .mockResolvedValueOnce(imagesPage([]))
      .mockResolvedValueOnce(filterSettings(true))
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
      .mockResolvedValueOnce(imagesPage([]))
      .mockResolvedValueOnce(filterSettings(true))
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

  it('shows no card when the filtering switch lookup fails', async () => {
    global.fetch
      .mockResolvedValueOnce(imagesPage([]))
      .mockRejectedValue(new Error('Network error'));

    expect(await getNextImage()).toBeNull();

    expect(emptyCard.hidden).toBe(true);
    expect(filterCard.hidden).toBe(true);
    expect(middle.classList.contains('has-setup-card')).toBe(false);
  });

  it('shows no card when the filtering switch is missing', async () => {
    global.fetch
      .mockResolvedValueOnce(imagesPage([]))
      .mockResolvedValueOnce(
        jsonApiResponse({ data: [], links: {}, meta: {} }),
      );

    await getNextImage();

    expect(emptyCard.hidden).toBe(true);
    expect(filterCard.hidden).toBe(true);
  });

  it('hides a shown card when a later switch lookup fails', async () => {
    global.fetch
      .mockResolvedValueOnce(imagesPage([]))
      .mockResolvedValueOnce(filterSettings(false));
    await getNextImage();
    expect(emptyCard.hidden).toBe(false);

    global.fetch
      .mockResolvedValueOnce(imagesPage([]))
      .mockRejectedValue(new Error('Network error'));
    await getNextImage();

    expect(emptyCard.hidden).toBe(true);
    expect(filterCard.hidden).toBe(true);
    expect(middle.classList.contains('has-setup-card')).toBe(false);
  });

  it('leaves the filter card hidden when the first filter lookup fails', async () => {
    global.fetch
      .mockResolvedValueOnce(imagesPage([]))
      .mockResolvedValueOnce(filterSettings(true))
      .mockRejectedValue(new Error('Network error'));

    expect(await getNextImage()).toBeNull();

    expect(filterCard.hidden).toBe(true);
    expect(emptyCard.hidden).toBe(true);
    expect(middle.classList.contains('has-setup-card')).toBe(false);
  });

  it('keeps the last filter text when a later filter lookup fails', async () => {
    global.fetch
      .mockResolvedValueOnce(imagesPage([]))
      .mockResolvedValueOnce(filterSettings(true))
      .mockResolvedValueOnce(activeFilters(['Beach']));
    await getNextImage();

    global.fetch
      .mockResolvedValueOnce(imagesPage([]))
      .mockResolvedValueOnce(filterSettings(true))
      .mockRejectedValue(new Error('Network error'));
    await getNextImage();

    expect(filterCard.hidden).toBe(false);
    expect(document.getElementById('setup-card-filter-line').textContent).toBe(
      'Active filter: Beach',
    );
  });

  it('hides the cards once photos appear, with no page reload', async () => {
    global.fetch
      .mockResolvedValueOnce(imagesPage([]))
      .mockResolvedValueOnce(filterSettings(false))
      .mockResolvedValueOnce(imagesPage(['img-1']))
      .mockResolvedValueOnce({ status: 201, ok: true });

    expect(await getNextImage()).toBeNull();
    expect(emptyCard.hidden).toBe(false);

    const next = await getNextImage();

    expect(next.id).toBe('img-1');
    expect(emptyCard.hidden).toBe(true);
    expect(filterCard.hidden).toBe(true);
    expect(middle.classList.contains('has-setup-card')).toBe(false);
    // With a photo to show, the filtering switch is not looked up.
    expect(
      global.fetch.mock.calls.filter(([url]) =>
        String(url).includes('library_filter_settings'),
      ),
    ).toHaveLength(1);
  });

  describe('fade-in', () => {
    const FADE = 'bar-fade-in';
    let logo;

    beforeEach(() => {
      logo = middle.querySelector('.splash-logo');
    });

    function showEmpty() {
      global.fetch
        .mockResolvedValueOnce(imagesPage([]))
        .mockResolvedValueOnce(filterSettings(false));
      return getNextImage();
    }

    function showFilter() {
      global.fetch
        .mockResolvedValueOnce(imagesPage([]))
        .mockResolvedValueOnce(filterSettings(true))
        .mockResolvedValueOnce(activeFilters(['Beach']));
      return getNextImage();
    }

    function showPhoto() {
      global.fetch
        .mockResolvedValueOnce(imagesPage(['img-1']))
        .mockResolvedValueOnce({ status: 201, ok: true });
      return getNextImage();
    }

    it('fades a card and the small logo in when the card appears', async () => {
      expect(emptyCard.classList.contains(FADE)).toBe(false);
      expect(logo.classList.contains(FADE)).toBe(false);

      await showEmpty();

      expect(emptyCard.classList.contains(FADE)).toBe(true);
      expect(logo.classList.contains(FADE)).toBe(true);
      expect(filterCard.classList.contains(FADE)).toBe(false);
    });

    it('does not replay the fade on a refill while the card stays shown', async () => {
      await showEmpty();
      const cardAdd = vi.spyOn(emptyCard.classList, 'add');
      const cardRemove = vi.spyOn(emptyCard.classList, 'remove');
      const logoAdd = vi.spyOn(logo.classList, 'add');
      const logoRemove = vi.spyOn(logo.classList, 'remove');

      await showEmpty();

      expect(emptyCard.hidden).toBe(false);
      expect(emptyCard.classList.contains(FADE)).toBe(true);
      expect(cardAdd).not.toHaveBeenCalledWith(FADE);
      expect(cardRemove).not.toHaveBeenCalledWith(FADE);
      expect(logoAdd).not.toHaveBeenCalledWith(FADE);
      expect(logoRemove).not.toHaveBeenCalledWith(FADE);
    });

    it('drops the fade on hide and adds it again when the card returns', async () => {
      await showEmpty();
      await showPhoto();

      expect(emptyCard.hidden).toBe(true);
      expect(emptyCard.classList.contains(FADE)).toBe(false);
      expect(logo.classList.contains(FADE)).toBe(false);

      await showEmpty();

      expect(emptyCard.classList.contains(FADE)).toBe(true);
      expect(logo.classList.contains(FADE)).toBe(true);
    });

    it('fades the new card in on a switch between the cards', async () => {
      await showEmpty();
      const logoAdd = vi.spyOn(logo.classList, 'add');

      await showFilter();

      expect(filterCard.hidden).toBe(false);
      expect(filterCard.classList.contains(FADE)).toBe(true);
      expect(emptyCard.classList.contains(FADE)).toBe(false);
      // The small logo stays on screen, so it does not fade again.
      expect(logoAdd).not.toHaveBeenCalledWith(FADE);

      await showEmpty();

      expect(emptyCard.classList.contains(FADE)).toBe(true);
      expect(filterCard.classList.contains(FADE)).toBe(false);
    });
  });

  it('keeps the cards as they are when the request fails', async () => {
    global.fetch.mockRejectedValueOnce(new Error('Network error'));

    expect(await getNextImage()).toBeNull();

    expect(emptyCard.hidden).toBe(true);
    expect(filterCard.hidden).toBe(true);
  });
});
