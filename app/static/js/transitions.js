/** Luminaire Journeys — 纸页转场、导航与滚动显现 */
(() => {
  'use strict';

  const body = document.body;
  const main = document.querySelector('.page-transition');
  const turnSheet = document.querySelector('.page-turn-sheet');
  const turnLeaf = turnSheet?.querySelector('.page-turn-sheet__leaf');
  const toggle = document.querySelector('.nav-toggle');
  const navigation = document.querySelector('.nav-links');
  const motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
  const turnKey = 'luminaire-page-turn';
  const leaveDuration = 200;
  const arrivalDuration = 240;
  const navigationCommitDelay = 140;
  let leaving = false;
  let pendingDestination = null;
  let navigationTimer = null;
  let recoveryTimer = null;
  let arrivalTimer = null;
  let arrivalFrame = null;
  let leaveAnimationHandler = null;

  // 页面内功能即使显式请求 smooth，也要尊重系统的“减少动态效果”。
  if (!window.__luminaireScrollMotionPatched && Element.prototype.scrollIntoView) {
    const nativeScrollIntoView = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function scrollIntoViewWithMotionPreference(options) {
      if (motionQuery.matches && options && typeof options === 'object') {
        return nativeScrollIntoView.call(this, {...options, behavior: 'auto'});
      }
      return nativeScrollIntoView.call(this, options);
    };
    window.__luminaireScrollMotionPatched = true;
  }

  const setNavigationOpen = (open, returnFocus = false) => {
    if (!toggle || !navigation) return;
    navigation.classList.toggle('open', open);
    toggle.setAttribute('aria-expanded', String(open));
    const labelKey = open ? 'nav.collapse_aria' : 'nav.toggle_aria';
    const fallback = open ? '收起导航' : '展开导航';
    toggle.setAttribute('aria-label', window.t ? window.t(labelKey) : fallback);
    if (!open && returnFocus) toggle.focus();
  };

  if (toggle && navigation) {
    toggle.addEventListener('click', () => setNavigationOpen(!navigation.classList.contains('open')));
    navigation.addEventListener('click', event => {
      if (event.target.closest('a')) setNavigationOpen(false);
    });
    document.addEventListener('click', event => {
      if (!navigation.contains(event.target) && !toggle.contains(event.target)) setNavigationOpen(false);
    });
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && navigation.classList.contains('open')) {
        event.preventDefault();
        setNavigationOpen(false, true);
      }
    });
  }

  const revealElements = document.querySelectorAll('[data-reveal]');
  if ('IntersectionObserver' in window && !motionQuery.matches) {
    const observer = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-visible');
          observer.unobserve(entry.target);
        }
      });
    }, {threshold: 0.12, rootMargin: '0px 0px -5% 0px'});
    revealElements.forEach(element => observer.observe(element));
  } else {
    revealElements.forEach(element => element.classList.add('is-visible'));
  }

  const clearTimer = timer => {
    if (timer !== null) window.clearTimeout(timer);
  };

  const clearNavigationWait = () => {
    clearTimer(navigationTimer);
    navigationTimer = null;
    if (turnLeaf && leaveAnimationHandler) turnLeaf.removeEventListener('animationend', leaveAnimationHandler);
    leaveAnimationHandler = null;
  };

  const resetTurnState = () => {
    leaving = false;
    pendingDestination = null;
    clearNavigationWait();
    clearTimer(recoveryTimer);
    recoveryTimer = null;
    body.classList.remove('is-page-leaving', 'paper-corner-lift');
    body.removeAttribute('aria-busy');
    main?.classList.remove('is-leaving');
    try { sessionStorage.removeItem(turnKey); } catch (_) {}
  };

  const clearArrival = () => {
    clearTimer(arrivalTimer);
    arrivalTimer = null;
    if (arrivalFrame !== null) window.cancelAnimationFrame(arrivalFrame);
    arrivalFrame = null;
    body.classList.remove('page-turn-arrival', 'page-turn-arrival-active');
  };

  const resolveTurnDestination = link => {
    if (!link || link.matches('[target], [download], [data-browse-folder], [data-no-transition]')) return null;
    const href = link.getAttribute('href');
    if (!href || href.startsWith('#') || href.startsWith('javascript:')) return null;

    let destination;
    try {
      destination = new URL(href, window.location.href);
    } catch (_) {
      return null;
    }
    if (destination.protocol !== 'http:' && destination.protocol !== 'https:') return null;
    if (destination.origin !== window.location.origin) return null;
    if (destination.pathname === window.location.pathname && destination.search === window.location.search) return null;
    return destination;
  };

  const commitNavigation = () => {
    const destination = pendingDestination;
    pendingDestination = null;
    clearNavigationWait();
    if (!destination) {
      resetTurnState();
      return;
    }

    try {
      window.location.assign(destination.href);
      // 如果浏览器或 beforeunload 取消了导航，不把当前页永久锁住。
      recoveryTimer = window.setTimeout(() => {
        if (document.visibilityState === 'visible') resetTurnState();
      }, 900);
    } catch (_) {
      resetTurnState();
    }
  };

  let arrivedFromTurn = false;
  try {
    const storedTurn = sessionStorage.getItem(turnKey);
    arrivedFromTurn = storedTurn === 'right-to-left' || storedTurn === '1';
    sessionStorage.removeItem(turnKey);
  } catch (_) {
    // 禁用会话存储时仍可使用普通的离场动画。
  }
  if (arrivedFromTurn && !motionQuery.matches && turnSheet) {
    body.classList.add('page-turn-arrival');
    arrivalFrame = requestAnimationFrame(() => {
      arrivalFrame = null;
      if (!body.classList.contains('page-turn-arrival')) return;
      body.classList.add('page-turn-arrival-active');
      // 从动画真正开始时计时，后台标签页恢复时不会直接跳过整段翻页。
      arrivalTimer = window.setTimeout(clearArrival, arrivalDuration + 30);
    });
  }

  document.querySelectorAll('a[href]').forEach(link => {
    if (resolveTurnDestination(link)) {
      link.addEventListener('pointerenter', event => {
        if (event.pointerType !== 'touch' && !motionQuery.matches && !leaving) body.classList.add('paper-corner-lift');
      });
      link.addEventListener('pointerleave', () => body.classList.remove('paper-corner-lift'));
      link.addEventListener('focus', () => {
        if (!motionQuery.matches && !leaving) body.classList.add('paper-corner-lift');
      });
      link.addEventListener('blur', () => body.classList.remove('paper-corner-lift'));
    }

    link.addEventListener('click', event => {
      if (leaving) {
        event.preventDefault();
        return;
      }
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const destination = resolveTurnDestination(link);
      if (!destination || motionQuery.matches) return;

      event.preventDefault();
      leaving = true;
      pendingDestination = destination;
      body.classList.remove('paper-corner-lift');
      body.classList.add('is-page-leaving');
      body.setAttribute('aria-busy', 'true');
      main?.classList.add('is-leaving');
      try { sessionStorage.setItem(turnKey, 'right-to-left'); } catch (_) {}
      if (turnLeaf) {
        leaveAnimationHandler = animationEvent => {
          if (animationEvent.animationName === 'paperLeafCover') commitNavigation();
        };
        turnLeaf.addEventListener('animationend', leaveAnimationHandler);
      }
      // 纸页在快速缓动下已遮住主要内容时就开始导航；新页接续揭页，点击体感不等待整段动画。
      navigationTimer = window.setTimeout(commitNavigation, Math.min(leaveDuration, navigationCommitDelay));
    });
  });

  const onMotionPreferenceChange = event => {
    if (!event.matches) return;
    revealElements.forEach(element => element.classList.add('is-visible'));
    body.classList.remove('paper-corner-lift');
    clearArrival();
    if (leaving) commitNavigation();
  };
  if (motionQuery.addEventListener) motionQuery.addEventListener('change', onMotionPreferenceChange);
  else if (motionQuery.addListener) motionQuery.addListener(onMotionPreferenceChange);

  window.addEventListener('pageshow', event => {
    if (!event.persisted) return;
    resetTurnState();
    clearArrival();
  });
})();
