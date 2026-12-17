/* A visible entry point to the existing, free selection/occurrence tools.
 * Dotted words mean selectable text, never a verified citation. */
(function () {
  'use strict';
  var roots = [];
  var active = false;
  var previousMode = 'custom';
  var observer;

  function currentMode() {
    return typeof window.dgeCurrentSelectionMode === 'function'
      ? window.dgeCurrentSelectionMode() : 'custom';
  }

  function decorateWords() {
    roots.forEach(function (root) {
      root.querySelectorAll('.dge-word').forEach(function (word) {
        // Citation links and controls retain their own meaning and keyboard action.
        var eligible = !word.closest('a, button, .dge-ref[data-ref-href]') &&
          !word.querySelector('a, button') && /[\p{L}\p{N}]/u.test(word.textContent);
        if (active && eligible && !word.hasAttribute('tabindex') && !word.hasAttribute('role')) {
          word.setAttribute('data-word-explore', 'true');
          word.setAttribute('tabindex', '0');
          word.setAttribute('role', 'button');
        } else if ((!active || !eligible) && word.hasAttribute('data-word-explore')) {
          word.removeAttribute('data-word-explore');
          // A late annotation pass may already have promoted it to a link.
          if (word.getAttribute('role') === 'button') {
            word.removeAttribute('tabindex');
            word.removeAttribute('role');
          }
        }
      });
    });
  }

  function sync() {
    var mode = currentMode();
    active = mode === 'word';
    if (!active) previousMode = mode;
    var button = document.getElementById('wordExploreToggle');
    var hint = document.getElementById('wordExploreHint');
    if (button) {
      button.setAttribute('aria-pressed', String(active));
      button.textContent = active ? 'Explore words: on' : 'Explore words';
    }
    if (hint) hint.textContent = active
      ? 'Tap an underlined word, or focus it and press Enter, then choose Find occurrences. Word matches are not citations.'
      : mode === 'off'
        ? 'Word selection is off. Turn on Explore words to find occurrences in the library.'
        : 'Select a word or phrase, then choose Find occurrences to search the library.';
    decorateWords();
  }

  function init() {
    var button = document.getElementById('wordExploreToggle');
    if (!button) return;
    roots = ['shlokaList', 'readingCardWrap'].map(function (id) {
      return document.getElementById(id);
    }).filter(Boolean);
    button.addEventListener('click', function () {
      if (typeof window.dgeSetSelectionMode !== 'function') return;
      window.dgeSetSelectionMode(active ? previousMode : 'word');
    });
    document.addEventListener('dge:selection-mode', sync);
    roots.forEach(function (root) {
      root.addEventListener('keydown', function (event) {
        if (!active || (event.key !== 'Enter' && event.key !== ' ')) return;
        var word = event.target.closest('[data-word-explore]');
        if (!word || word.closest('.dge-ref[data-ref-href]')) return;
        if (typeof window.dgeOpenWordToolsForElement !== 'function') return;
        event.preventDefault();
        event.stopPropagation();
        window.dgeOpenWordToolsForElement(word);
      });
    });
    // Verses are rebuilt on pagination, script changes and commentary toggles.
    observer = new MutationObserver(decorateWords);
    roots.forEach(function (root) {
      observer.observe(root, { childList: true, subtree: true, attributes: true,
        attributeFilter: ['class', 'data-ref-href'] });
    });
    sync();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
