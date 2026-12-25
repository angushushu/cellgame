/* Page theme: dark (default) or light, remembered per browser.
 *
 * Load in <head> without defer, so the page never flashes the wrong theme.
 * Sets <html data-theme>; every element with data-theme-toggle switches the
 * theme on click and shows its state in aria-pressed. Fires a
 * 'celltide:theme' window event, which the world map listens for.
 */
(function () {
  'use strict';
  // The game was called CellGame: keep what this browser saved under that name (macros, theme, view).
  try {
    for (const old of Object.keys(localStorage).filter(key => key.startsWith('cellgame.'))) {
      const key = old.replace('cellgame.', 'celltide.');
      if (localStorage.getItem(key) === null) localStorage.setItem(key, localStorage.getItem(old));
      localStorage.removeItem(old);
    }
  } catch (_) { /* private mode: nothing was saved */ }
  const KEY = 'celltide.theme', html = document.documentElement;
  function stored() {
    try { return localStorage.getItem(KEY); } catch (_) { return null; }
  }
  function sync() {
    const light = html.dataset.theme === 'light', label = light ? '切换到深色模式' : '切换到浅色模式';
    for (const button of document.querySelectorAll('[data-theme-toggle]')) {
      button.setAttribute('aria-pressed', String(light));
      button.setAttribute('aria-label', label);
      button.title = label;
    }
  }
  function apply(theme, save) {
    html.dataset.theme = theme === 'light' ? 'light' : 'dark';
    if (save) {
      try { localStorage.setItem(KEY, html.dataset.theme); } catch (_) { /* private mode: not remembered */ }
    }
    sync();
    window.dispatchEvent(new Event('celltide:theme'));
  }
  apply(stored(), false);
  document.addEventListener('DOMContentLoaded', () => {
    for (const button of document.querySelectorAll('[data-theme-toggle]')) {
      button.addEventListener('click', () => apply(html.dataset.theme === 'light' ? 'dark' : 'light', true));
    }
    sync();
  });
})();
