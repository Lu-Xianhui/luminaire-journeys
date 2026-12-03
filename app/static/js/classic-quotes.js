(() => {
  'use strict';

  const QUOTES = Object.freeze([
    Object.freeze({
      id: 'wang-wei-zhongnan-bieye',
      text: '行到水穷处，坐看云起时。',
      source: '王维《终南别业》',
      sourceUrl: 'https://zh.wikisource.org/wiki/%E7%B5%82%E5%8D%97%E5%88%A5%E6%A5%AD',
      lang: 'zh-Hans'
    }),
    Object.freeze({
      id: 'wang-wei-shanju-qiuming',
      text: '明月松间照，清泉石上流。',
      source: '王维《山居秋暝》',
      sourceUrl: 'https://zh.wikisource.org/wiki/%E5%B1%B1%E5%B1%85%E7%A7%8B%E6%9A%9D',
      lang: 'zh-Hans'
    }),
    Object.freeze({
      id: 'su-shi-yinhu-shang',
      text: '水光潋滟晴方好，山色空蒙雨亦奇。',
      source: '苏轼《饮湖上初晴后雨》',
      sourceUrl: 'https://zh.wikisource.org/wiki/%E9%A3%B2%E6%B9%96%E4%B8%8A%E5%88%9D%E6%99%B4%E5%BE%8C%E9%9B%A8',
      lang: 'zh-Hans'
    }),
    Object.freeze({
      id: 'li-bai-zaofa-baidicheng',
      text: '朝辞白帝彩云间，千里江陵一日还。',
      source: '李白《早发白帝城》',
      sourceUrl: 'https://zh.wikisource.org/wiki/%E6%97%A9%E7%99%BC%E7%99%BD%E5%B8%9D%E5%9F%8E',
      lang: 'zh-Hans'
    }),
    Object.freeze({
      id: 'basho-okuno-prologue',
      text: '月日は百代の過客にしてゆきかふ年も又旅人なり。',
      source: '松尾芭蕉《おくのほそ道》',
      sourceUrl: 'https://ja.wikisource.org/wiki/%E3%81%8A%E3%81%8F%E3%81%AE%E3%81%BB%E3%81%9D%E9%81%93',
      lang: 'ja'
    }),
    Object.freeze({
      id: 'basho-araumi',
      text: 'あら海や佐渡に橫たふ天河',
      source: '松尾芭蕉《おくのほそ道》',
      sourceUrl: 'https://ja.wikisource.org/wiki/%E3%81%8A%E3%81%8F%E3%81%AE%E3%81%BB%E3%81%9D%E9%81%93',
      lang: 'ja'
    }),
    Object.freeze({
      id: 'basho-shizukesa',
      text: '閑さや岩にしみ込せみの聲',
      source: '松尾芭蕉《おくのほそ道》',
      sourceUrl: 'https://ja.wikisource.org/wiki/%E3%81%8A%E3%81%8F%E3%81%AE%E3%81%BB%E3%81%9D%E9%81%93',
      lang: 'ja'
    }),
    Object.freeze({
      id: 'ise-monogatari-karagoromo',
      text: 'から衣きつゝなれにしつましあれは遙々きぬる旅をしそ思',
      source: '《伊勢物語》',
      sourceUrl: 'https://ja.wikisource.org/wiki/%E4%BC%8A%E5%8B%A2%E7%89%A9%E8%AA%9E',
      lang: 'ja'
    }),
    Object.freeze({
      id: 'buson-harunoumi',
      text: '春の海終日のたりのたり哉',
      source: '与謝蕪村《蕪村句集》',
      sourceUrl: 'https://ja.wikisource.org/wiki/Author:%E4%B8%8E%E8%AC%9D%E8%95%AA%E6%9D%91',
      lang: 'ja'
    }),
    Object.freeze({
      id: 'stevenson-travels-with-a-donkey',
      text: 'I travel not to go anywhere, but to go. I travel for travel’s sake. The great affair is to move;',
      source: 'Robert Louis Stevenson, Travels with a Donkey in the Cévennes',
      sourceUrl: 'https://www.gutenberg.org/files/535/535-h/535-h.htm',
      lang: 'en'
    }),
    Object.freeze({
      id: 'whitman-open-road',
      text: 'Afoot and light-hearted I take to the open road,\nHealthy, free, the world before me,\nThe long brown path before me leading wherever I choose.',
      source: 'Walt Whitman, Song of the Open Road',
      sourceUrl: 'https://www.gutenberg.org/files/1322/1322-h/1322-h.htm',
      lang: 'en'
    }),
    Object.freeze({
      id: 'thoreau-walden-dawn',
      text: 'Only that day dawns to which we are awake. There is more day to dawn. The sun is but a morning star.',
      source: 'Henry David Thoreau, Walden',
      sourceUrl: 'https://www.gutenberg.org/files/205/205-h/205-h.htm',
      lang: 'en'
    }),
    Object.freeze({
      id: 'austen-northanger-adventures',
      text: 'If adventures will not befall a young lady in her own village, she must seek them abroad.',
      source: 'Jane Austen, Northanger Abbey',
      sourceUrl: 'https://www.gutenberg.org/files/121/121-h/121-h.htm',
      lang: 'en'
    })
  ]);

  const card = document.getElementById('classic-quote-card');
  const block = document.getElementById('classic-quote-block');
  const quoteText = document.getElementById('classic-quote-text');
  const sourceLink = document.getElementById('classic-quote-source');
  const nextButton = document.getElementById('classic-quote-next');
  const announcer = document.getElementById('classic-quote-announcer');
  if (!card || !block || !quoteText || !sourceLink || !nextButton || !announcer) return;

  const storageKey = 'luminaire.classicQuote.last';
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  let currentId = '';

  function readLastId() {
    try {
      return window.sessionStorage.getItem(storageKey) || '';
    } catch (_) {
      return '';
    }
  }

  function remember(id) {
    try {
      window.sessionStorage.setItem(storageKey, id);
    } catch (_) {
      // 隐私模式禁用存储时仍可正常随机轮换。
    }
  }

  function chooseNext(excludedId) {
    const candidates = QUOTES.filter(quote => quote.id !== excludedId);
    const pool = candidates.length ? candidates : QUOTES;
    return pool[Math.floor(Math.random() * pool.length)];
  }

  function render(quote, announce = false) {
    currentId = quote.id;
    quoteText.textContent = quote.text;
    quoteText.lang = quote.lang;
    sourceLink.textContent = `— ${quote.source}`;
    sourceLink.href = quote.sourceUrl;
    sourceLink.lang = quote.lang;
    block.setAttribute('cite', quote.sourceUrl);
    card.dataset.quoteId = quote.id;
    remember(quote.id);

    if (!reducedMotion && typeof quoteText.animate === 'function') {
      quoteText.animate(
        [
          {opacity: 0.18, transform: 'translateY(5px)'},
          {opacity: 1, transform: 'translateY(0)'}
        ],
        {duration: 420, easing: 'cubic-bezier(.22,.8,.28,1)'}
      );
    }
    if (announce) {
      announcer.textContent = '';
      window.requestAnimationFrame(() => {
        announcer.textContent = `${quote.text} — ${quote.source}`;
      });
    }
  }

  render(chooseNext(readLastId()));
  nextButton.addEventListener('click', () => render(chooseNext(currentId), true));
})();
