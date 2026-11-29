const motion = window.matchMedia('(prefers-reduced-motion: no-preference)');
const stage = document.querySelector('.preview-stage');
const investigation = document.getElementById('investigation');
const investigationTitle = document.getElementById('investigation-title');
const panelMotion = 'cubic-bezier(.2,.65,.22,1)';

function activateTabs(group) {
  const views = [...group.querySelectorAll('[role="tab"]')].map(tab => ({
    tab,
    panel: document.getElementById(tab.getAttribute('aria-controls')),
  }));
  let active = views.find(({ tab }) => tab.getAttribute('aria-selected') === 'true');

  function setVisibility(view, selected) {
    view.tab.tabIndex = selected ? 0 : -1;
    view.tab.setAttribute('aria-selected', String(selected));
    view.panel.inert = !selected;
    view.panel.hidden = !selected;
  }

  function select(tab, focus = false) {
    const next = views.find(view => view.tab === tab);
    if (!next) return;
    if (focus) next.tab.focus();
    if (next === active) return;

    const previous = active;
    active = next;
    views.forEach(view => {
      view.panel.getAnimations().forEach(animation => animation.cancel());
      view.panel.style.removeProperty('z-index');
      setVisibility(view, view === next);
    });
    if (!motion.matches) return;

    const isDemo = group.classList.contains('demo-tabs');
    previous.panel.hidden = false;
    next.panel.style.zIndex = '1';
    const exit = previous.panel.animate([
      { opacity: 1, filter: 'blur(0)', transform: 'translateY(0)' },
      { opacity: 0, filter: 'blur(5px)', transform: 'translateY(-10px)' },
    ], { duration: 240, easing: panelMotion, fill: 'forwards' });
    exit.onfinish = () => {
      if (active !== previous) previous.panel.hidden = true;
      exit.cancel();
    };
    next.panel.animate([
      { opacity: 0, filter: 'blur(7px)', transform: 'translateY(20px) scale(.992)' },
      { opacity: 1, filter: 'blur(0)', transform: 'translateY(0) scale(1)' },
    ], { duration: isDemo ? 780 : 390, easing: panelMotion });
  }

  views.forEach(view => {
    view.panel.dataset.tabsPanel = '';
    setVisibility(view, view === active);
    view.tab.addEventListener('click', () => select(view.tab));
  });
  group.addEventListener('keydown', event => {
    const index = views.findIndex(view => view.tab === event.target);
    if (index < 0) return;
    const vertical = group.getAttribute('aria-orientation') === 'vertical'
      && getComputedStyle(group).display === 'grid';
    const previous = vertical ? 'ArrowUp' : 'ArrowLeft';
    const next = vertical ? 'ArrowDown' : 'ArrowRight';
    let target;
    if (event.key === previous) target = (index - 1 + views.length) % views.length;
    if (event.key === next) target = (index + 1) % views.length;
    if (event.key === 'Home') target = 0;
    if (event.key === 'End') target = views.length - 1;
    if (target === undefined) return;
    event.preventDefault();
    select(views[target].tab, true);
  });
  return select;
}

const railTabs = document.querySelector('.rail-tabs');
if (railTabs) activateTabs(railTabs);
const selectDemo = activateTabs(document.querySelector('.demo-tabs'));
document.querySelectorAll('[data-open-tab]').forEach(button => {
  button.addEventListener('click', () => selectDemo(document.getElementById(button.dataset.openTab), true));
});

function revealInvestigation() {
  if (!investigation.hidden) return;
  investigation.hidden = false;
  investigation.dataset.revealed = '';
}

if (investigation.hasAttribute('data-scroll-preview')) {
  const observer = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) return;
    investigation.dataset.revealed = '';
    observer.disconnect();
  }, { threshold: .16 });
  observer.observe(investigation.querySelector('.demo-stage'));
} else {
  investigation.hidden = true;
}
document.querySelectorAll('[data-open-demo]').forEach(link => {
  link.setAttribute('aria-controls', investigation.id);
  link.addEventListener('click', event => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    revealInvestigation();
    if (location.hash !== '#investigation') history.pushState(null, '', '#investigation');
    investigationTitle.focus({ preventScroll: true });
    investigation.scrollIntoView({ behavior: motion.matches ? 'smooth' : 'instant', block: 'start' });
  });
});

function restoreDeepLink() {
  if (location.hash === '#investigation') {
    revealInvestigation();
    requestAnimationFrame(() => investigation.scrollIntoView({ behavior: 'instant', block: 'start' }));
  }
}
window.addEventListener('hashchange', restoreDeepLink);
restoreDeepLink();

const appPreviews = [...document.querySelectorAll('iframe.app-preview')];
if (appPreviews.length) {
  window.addEventListener('message', event => {
    if (event.origin !== window.location.origin) return;
    const appPreview = appPreviews.find(frame => event.source === frame.contentWindow);
    if (!appPreview) return;
    const { type, height } = event.data ?? {};
    if (type === 'ledgerguard-case-preview-size' && Number.isInteger(height) && height > 0 && height < 10000) {
      appPreview.style.setProperty('--case-preview-height', height + 'px');
    }
  });
}

const collaboration = document.getElementById('collaboration');
if (collaboration) {
  const observer = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) return;
    collaboration.dataset.revealed = '';
    observer.disconnect();
  }, { threshold: .12 });
  observer.observe(collaboration.querySelector('.collaboration-embed'));
}

const sourceButtons = [...document.querySelectorAll('[data-source]')];
function selectSource(button) {
  sourceButtons.forEach(item => {
    const selected = item === button;
    item.setAttribute('aria-pressed', String(selected));
    document.getElementById(item.dataset.source).hidden = !selected;
  });
}
sourceButtons.forEach(button => button.addEventListener('click', () => selectSource(button)));

function waitForStep() {
  return motion.matches ? new Promise(resolve => setTimeout(resolve, 380)) : Promise.resolve();
}

document.querySelectorAll('[data-run]').forEach(button => {
  const screen = button.closest('.demo-screen');
  const checks = [...screen.querySelectorAll('.check-status')];
  const summary = screen.querySelector('[data-summary]');
  const continuation = screen.querySelector('[data-open-tab]');
  const isAgent = button.dataset.run === 'agent';
  const initialStatus = isAgent ? '待查询' : '待检查';

  button.addEventListener('click', async () => {
    button.disabled = true;
    button.textContent = isAgent ? '查证中…' : '检查中…';
    summary.textContent = isAgent ? '正在核对三类来源' : '正在运行三项检查';
    delete summary.dataset.state;
    continuation.hidden = true;
    checks.forEach(check => {
      delete check.dataset.state;
      check.textContent = initialStatus;
    });

    for (const check of checks) {
      check.dataset.state = 'active';
      check.textContent = '核对中…';
      if (isAgent) selectSource(check.closest('button'));
      await waitForStep();
      check.dataset.state = check.dataset.outcome;
      check.textContent = check.dataset.result;
    }
    summary.textContent = isAgent ? '查证结果 · 历史报价授权待确认' : '初筛结果 · 金额一致，报价适用性待核验';
    summary.dataset.state = 'warn';
    continuation.hidden = false;
    button.textContent = isAgent ? '重新查证' : '重新初筛';
    button.disabled = false;
  });
});

const review = document.getElementById('review-form');
const reviewStatus = review.querySelector('[role="status"]');
const opinion = review.elements.namedItem('opinion');
const storageKey = 'ledgerguard-product-v6-review';

function showOpinion(text) {
  review.querySelector('[data-saved-decision]').textContent = '保留待核验';
  review.querySelector('[data-saved-opinion]').textContent = text;
  review.querySelector('.saved-opinion').hidden = false;
}

if (opinion) {
  let saved;
  try { saved = sessionStorage.getItem(storageKey); } catch { /* The form remains available in memory. */ }
  if (saved?.trim() && saved.length <= opinion.maxLength) {
    opinion.value = saved;
    showOpinion(saved);
  }
  opinion.addEventListener('input', () => opinion.setCustomValidity(''));
}

review.addEventListener('change', () => {
  reviewStatus.textContent = '';
  delete reviewStatus.dataset.state;
});
review.addEventListener('submit', event => {
  event.preventDefault();
  const needsAuthorization = new FormData(review).get('decision') === 'confirm';
  if (opinion) {
    const text = opinion.value.trim();
    if (!text) {
      opinion.setCustomValidity('请填写复核意见。');
      opinion.reportValidity();
      return;
    }
    if (!needsAuthorization) {
      try { sessionStorage.setItem(storageKey, text); } catch { /* The result stays visible in the current page. */ }
      showOpinion(text);
    }
  }
  reviewStatus.textContent = needsAuthorization
    ? '缺少授权依据，仍需补查材料。'
    : (opinion ? '复核意见已保存。' : '演示意见已保存 · 保留待核验，继续补查授权。');
  reviewStatus.dataset.state = needsAuthorization ? 'warn' : 'pass';
});

let frame = 0;
function updateStage() {
  frame = 0;
  const top = stage.getBoundingClientRect().top;
  const fraction = (innerHeight * .87 - top) / (innerHeight * .52);
  stage.style.setProperty('--settle', String(Math.min(1, Math.max(0, fraction))));
}
function queueStageUpdate() {
  if (motion.matches && !frame) frame = requestAnimationFrame(updateStage);
}
function updatePreference() {
  if (motion.matches) {
    updateStage();
  } else {
    cancelAnimationFrame(frame);
    frame = 0;
    stage.style.removeProperty('--settle');
    document.querySelectorAll('[data-tabs-panel]').forEach(panel => {
      panel.getAnimations().forEach(animation => animation.cancel());
      panel.hidden = panel.inert;
    });
  }
}
window.addEventListener('scroll', queueStageUpdate, { passive: true });
window.addEventListener('resize', queueStageUpdate);
motion.addEventListener('change', updatePreference);
updatePreference();
