/**
 * Tests for the setup cards the frame shows when there is no photo to show.
 * The filtering switch picks the card: off shows the empty-library card, on
 * shows the filter card, which also covers an empty folder.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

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

  describe('motion', () => {
    const IN = 'setup-card-in';
    const SWAP_IN = 'setup-card-swap-in';
    const OUT = 'setup-card-out';
    const LEAVE = 'setup-card-leave';
    // bar-fade-in is the bars' own fade; the cards no longer use it.
    const MOTION = [IN, SWAP_IN, OUT, LEAVE, 'bar-fade-in'];

    beforeEach(() => {
      // Stand-in for the base.css timings, so the fallback timer has a length.
      const style = document.createElement('style');
      style.textContent = `
        .setup-card-in { animation: barFadeIn 0.8s ease-out 0.2s both; }
        .setup-card-swap-in { animation: barFadeIn 0.8s ease-out both; }
        .setup-card-out { animation: cardFadeOut 0.4s ease-in both; }
        .setup-card-leave { animation: cardFadeOut 0.6s ease-in both; }
      `;
      document.head.appendChild(style);
    });

    afterEach(() => {
      vi.useRealTimers();
      delete window.matchMedia;
      document.head.innerHTML = '';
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

    function endAnimation(el) {
      el.dispatchEvent(new Event('animationend', { bubbles: true }));
    }

    function shownCards() {
      return [emptyCard, filterCard].filter((card) => !card.hidden);
    }

    function motionClasses(el) {
      return MOTION.filter((name) => el.classList.contains(name));
    }

    it('glides the logo and fades the card in when the first card appears', async () => {
      await showEmpty();

      expect(middle.classList.contains('has-setup-card')).toBe(true);
      expect(emptyCard.hidden).toBe(false);
      expect(motionClasses(emptyCard)).toEqual([IN]);
      expect(filterCard.hidden).toBe(true);
      expect(motionClasses(filterCard)).toEqual([]);
    });

    it('keeps the card as it is on a refill while it stays shown', async () => {
      await showEmpty();
      const add = vi.spyOn(emptyCard.classList, 'add');
      const remove = vi.spyOn(emptyCard.classList, 'remove');

      await showEmpty();

      expect(emptyCard.hidden).toBe(false);
      expect(add).not.toHaveBeenCalled();
      expect(remove).not.toHaveBeenCalled();
    });

    it('fades the old card out before the new card fades in', async () => {
      await showEmpty();
      endAnimation(emptyCard);

      await showFilter();

      // The old card is still fading out; the new one waits, hidden.
      expect(middle.classList.contains('has-setup-card')).toBe(true);
      expect(emptyCard.hidden).toBe(false);
      expect(motionClasses(emptyCard)).toEqual([OUT]);
      expect(filterCard.hidden).toBe(true);
      expect(shownCards()).toEqual([emptyCard]);

      endAnimation(emptyCard);

      expect(emptyCard.hidden).toBe(true);
      expect(motionClasses(emptyCard)).toEqual([]);
      expect(filterCard.hidden).toBe(false);
      expect(motionClasses(filterCard)).toEqual([SWAP_IN]);
      expect(shownCards()).toEqual([filterCard]);
    });

    it('switches back from the filter card to the empty card the same way', async () => {
      await showFilter();
      endAnimation(filterCard);

      await showEmpty();
      expect(shownCards()).toEqual([filterCard]);
      expect(motionClasses(filterCard)).toEqual([OUT]);

      endAnimation(filterCard);
      expect(shownCards()).toEqual([emptyCard]);
      expect(motionClasses(emptyCard)).toEqual([SWAP_IN]);
    });

    it('ignores an animationend from inside the card', async () => {
      emptyCard.innerHTML = '<p id="inner"></p>';
      await showEmpty();
      await showFilter();

      endAnimation(document.getElementById('inner'));

      expect(shownCards()).toEqual([emptyCard]);
    });

    it('falls back to a timer when the fade-out never reports its end', async () => {
      await showEmpty();
      vi.useFakeTimers();

      await showFilter();
      vi.advanceTimersByTime(300);
      expect(shownCards()).toEqual([emptyCard]);

      vi.advanceTimersByTime(300);
      expect(shownCards()).toEqual([filterCard]);
      expect(motionClasses(filterCard)).toEqual([SWAP_IN]);
    });

    it('fades the card out and glides the logo back when photos arrive', async () => {
      await showEmpty();
      endAnimation(emptyCard);

      const next = await showPhoto();

      expect(next.id).toBe('img-1');
      expect(middle.classList.contains('has-setup-card')).toBe(false);
      expect(emptyCard.hidden).toBe(false);
      expect(motionClasses(emptyCard)).toEqual([LEAVE]);

      endAnimation(emptyCard);

      expect(emptyCard.hidden).toBe(true);
      expect(motionClasses(emptyCard)).toEqual([]);
      expect(shownCards()).toEqual([]);
    });

    it('shows the wanted card once a fade-out ends, even if it changed meanwhile', async () => {
      await showEmpty();
      await showPhoto();
      expect(motionClasses(emptyCard)).toEqual([LEAVE]);

      await showFilter();
      expect(middle.classList.contains('has-setup-card')).toBe(true);
      expect(shownCards()).toEqual([emptyCard]);

      endAnimation(emptyCard);
      expect(shownCards()).toEqual([filterCard]);
    });

    describe('with reduced motion', () => {
      beforeEach(() => {
        window.matchMedia = vi.fn((query) => ({
          matches: query === '(prefers-reduced-motion: reduce)',
        }));
      });

      it('swaps the cards in place with no motion classes and no wait', async () => {
        await showEmpty();
        expect(shownCards()).toEqual([emptyCard]);
        expect(motionClasses(emptyCard)).toEqual([]);

        await showFilter();
        expect(shownCards()).toEqual([filterCard]);
        expect(motionClasses(emptyCard)).toEqual([]);
        expect(motionClasses(filterCard)).toEqual([]);
      });

      it('hides the card at once when photos arrive', async () => {
        await showEmpty();

        await showPhoto();

        expect(shownCards()).toEqual([]);
        expect(middle.classList.contains('has-setup-card')).toBe(false);
        expect(motionClasses(emptyCard)).toEqual([]);
      });
    });
  });
  it('keeps the cards as they are when the request fails', async () => {
    global.fetch.mockRejectedValueOnce(new Error('Network error'));

    expect(await getNextImage()).toBeNull();

    expect(emptyCard.hidden).toBe(true);
    expect(filterCard.hidden).toBe(true);
  });
});
