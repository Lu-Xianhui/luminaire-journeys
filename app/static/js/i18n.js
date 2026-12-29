(() => {
  'use strict';

  const dataNode = document.getElementById('i18n-data');
  let bundle = {};
  let locale = document.documentElement.dataset.locale || 'zh';
  if (dataNode) {
    try {
      const parsed = JSON.parse(dataNode.textContent || '{}');
      bundle = parsed.messages || {};
      if (parsed.locale) locale = parsed.locale;
    } catch (_) {}
  }

  function t(key, params) {
    let text = Object.prototype.hasOwnProperty.call(bundle, key) ? bundle[key] : key;
    if (params && typeof text === 'string') {
      text = text.replace(/\{([A-Za-z0-9_]+)\}/g, (match, name) =>
        Object.prototype.hasOwnProperty.call(params, name) ? String(params[name]) : match
      );
    }
    return text;
  }

  window.t = t;
  window.I18N = Object.freeze({ locale, t, messages: bundle });

  async function applyLanguage(code) {
    if (!code || code === locale) return;
    document.cookie = 'luminaire_lang=' + encodeURIComponent(code) + '; path=/; max-age=31536000; SameSite=Lax';
    try {
      await fetch('/api/language', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ lang: code })
      });
    } catch (_) {
      // Cookie is already set locally; reload still applies the language cleanly.
    }
    const url = new URL(window.location.href);
    url.searchParams.delete('lang');
    window.location.href = url.toString();
  }

  document.addEventListener('change', event => {
    const select = event.target.closest('[data-lang-select]');
    if (!select) return;
    applyLanguage(select.value);
  });
})();
