/** Small movements of paper and illustration, with no idle rendering loop. */
(() => {
  'use strict';
  const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const pointer = window.matchMedia('(hover: hover) and (pointer: fine)');
  const scenes = [...document.querySelectorAll('[data-atmosphere]')];
  const cards = [...document.querySelectorAll('[data-tilt]')];
  let frame = 0;
  let disposed = false;
  const states = scenes.map(element => ({element, visible: true, x: 0, y: 0, targetX: 0, targetY: 0}));

  function animate() {
    frame = 0;
    if (disposed || motion.matches || document.hidden) return;
    let moving = false;
    for (const state of states) {
      if (!state.visible) continue;
      state.x += (state.targetX - state.x) * .12;
      state.y += (state.targetY - state.y) * .12;
      if (Math.abs(state.targetX - state.x) > .05 || Math.abs(state.targetY - state.y) > .05) moving = true;
      state.element.style.setProperty('--pointer-x', state.x.toFixed(2) + 'px');
      state.element.style.setProperty('--pointer-y', state.y.toFixed(2) + 'px');
    }
    if (moving) frame = requestAnimationFrame(animate);
  }

  function schedule() {
    if (!frame && !disposed && !motion.matches && !document.hidden) frame = requestAnimationFrame(animate);
  }

  states.forEach(state => {
    state.element.addEventListener('pointermove', event => {
      if (!pointer.matches || motion.matches || event.pointerType === 'touch') return;
      const box = state.element.getBoundingClientRect();
      state.targetX = ((event.clientX - box.left) / Math.max(1, box.width) - .5) * 15;
      state.targetY = ((event.clientY - box.top) / Math.max(1, box.height) - .5) * 12;
      schedule();
    }, {passive: true});
    state.element.addEventListener('pointerleave', () => {
      state.targetX = state.targetY = 0;
      schedule();
    }, {passive: true});
  });

  cards.forEach(card => {
    card.addEventListener('pointermove', event => {
      if (!pointer.matches || motion.matches || event.pointerType === 'touch') return;
      const box = card.getBoundingClientRect();
      card.style.setProperty('--tilt-y', (((event.clientX - box.left) / Math.max(1, box.width) - .5) * 3).toFixed(2) + 'deg');
      card.style.setProperty('--tilt-x', (((event.clientY - box.top) / Math.max(1, box.height) - .5) * -2).toFixed(2) + 'deg');
    }, {passive: true});
    card.addEventListener('pointerleave', () => {
      card.style.removeProperty('--tilt-x');
      card.style.removeProperty('--tilt-y');
    }, {passive: true});
  });

  let scrollFrame = 0;
  function updateScroll() {
    scrollFrame = 0;
    if (disposed || motion.matches || document.hidden) return;
    for (const state of states) {
      if (!state.visible || !state.element.classList.contains('hero-visual')) continue;
      const box = state.element.getBoundingClientRect();
      const drift = Math.max(-12, Math.min(12, (innerHeight * .5 - box.top - box.height * .5) * .035));
      state.element.style.setProperty('--scroll-drift', drift.toFixed(2) + 'px');
    }
  }
  function onScroll() {
    if (!scrollFrame && !motion.matches && !document.hidden && !disposed) scrollFrame = requestAnimationFrame(updateScroll);
  }
  if (states.length) window.addEventListener('scroll', onScroll, {passive: true});

  let observer;
  if ('IntersectionObserver' in window) {
    observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        const state = states.find(item => item.element === entry.target);
        if (!state) continue;
        state.visible = entry.isIntersecting;
        entry.target.classList.toggle('motion-paused', !entry.isIntersecting || document.hidden);
      }
      onScroll();
    }, {rootMargin: '60px'});
    states.forEach(state => observer.observe(state.element));
  }

  function resetMotion() {
    cancelAnimationFrame(frame);
    cancelAnimationFrame(scrollFrame);
    frame = scrollFrame = 0;
    states.forEach(state => {
      state.x = state.y = state.targetX = state.targetY = 0;
      for (const name of ['--pointer-x', '--pointer-y', '--scroll-drift']) state.element.style.removeProperty(name);
      state.element.classList.toggle('motion-paused', document.hidden || !state.visible || motion.matches);
    });
    cards.forEach(card => {
      card.style.removeProperty('--tilt-x');
      card.style.removeProperty('--tilt-y');
    });
  }
  document.addEventListener('visibilitychange', resetMotion);
  motion.addEventListener('change', resetMotion);
  pointer.addEventListener('change', resetMotion);
  window.addEventListener('pagehide', () => { disposed = true; resetMotion(); observer?.disconnect(); });
  window.addEventListener('pageshow', event => {
    if (!event.persisted) return;
    disposed = false;
    states.forEach(state => observer?.observe(state.element));
    resetMotion();
    onScroll();
  });

  // Keep the quote's original text/source update and accessible announcement.
  const quote = document.getElementById('classic-quote-block');
  document.getElementById('classic-quote-next')?.addEventListener('click', () => {
    if (!quote || motion.matches) return;
    quote.classList.remove('quote-turn');
    requestAnimationFrame(() => { if (!disposed) quote.classList.add('quote-turn'); });
  });
  quote?.addEventListener('animationend', () => quote.classList.remove('quote-turn'));
  resetMotion();
})();
