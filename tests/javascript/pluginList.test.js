import { describe, it, expect, beforeEach, vi } from 'vitest';

const MAIN = '../../src/smplfrm/smplfrm/static/main.js';

/**
 * The frame page carries the active config's plugin list in a JSON data
 * element. main.js reads it once at load into the page config.
 */
describe('Plugin list on the frame page', () => {
  beforeEach(() => {
    vi.resetModules();
    document.body.innerHTML = '';
    global.window = Object.assign(global.window || {}, {
      SMPL_CONFIG: {
        host: 'http://frame.test',
        port: '8321',
        refreshInterval: 30000,
        transitionInterval: 10000,
      },
    });
  });

  function addDataElement(jsonText) {
    const element = document.createElement('script');
    element.type = 'application/json';
    element.id = 'smpl-plugins';
    element.textContent = jsonText;
    document.body.appendChild(element);
  }

  it('reads the plugin list from the data element', async () => {
    addDataElement('["weather", "spotify"]');
    await import(MAIN);
    expect(window.SMPL_CONFIG.plugins).toEqual(['weather', 'spotify']);
  });

  it('reads an empty list', async () => {
    addDataElement('[]');
    await import(MAIN);
    expect(window.SMPL_CONFIG.plugins).toEqual([]);
  });

  it('restores special characters escaped as unicode sequences', async () => {
    addDataElement(
      '["\\u003C/script\\u003E", "a\\u0026b", "q\\u0022\\u0027", "\\u2028\\u2029"]',
    );
    await import(MAIN);
    expect(window.SMPL_CONFIG.plugins).toEqual([
      '</script>',
      'a&b',
      'q"\'',
      '\u2028\u2029',
    ]);
  });

  it('keeps the list already on the page config when there is no data element', async () => {
    window.SMPL_CONFIG.plugins = ['weather'];
    await import(MAIN);
    expect(window.SMPL_CONFIG.plugins).toEqual(['weather']);
  });
});
