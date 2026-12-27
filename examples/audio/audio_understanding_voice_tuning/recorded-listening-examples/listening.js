// The standalone pages load this file directly. Vite imports the same player as a module.
'use strict';
document.querySelectorAll('[data-listening-example]').forEach(example => {
  const tablist = example.querySelector('[role="tablist"]');
  if (!(tablist instanceof HTMLElement)) return;
  const tabs = Array.from(tablist.querySelectorAll('[role="tab"]'))
    .filter(tab => tab instanceof HTMLButtonElement);
  const panels = Array.from(example.querySelectorAll('[data-listening-panel]'))
    .filter(panel => panel instanceof HTMLElement);
  // Keep both recordings visible if a tab is missing or points at the wrong panel.
  if (!tabs.length || tabs.length !== panels.length ||
      tabs.some((tab, i) => tab.getAttribute('aria-controls') !== panels[i].id)) return;

  const scoreCells = example.querySelectorAll('.call-scores [data-call]');
  /** @param {number} index */
  const select = index => {
    scoreCells.forEach(cell => {
      const current = Number(cell.getAttribute('data-call')) === index;
      cell.toggleAttribute('data-selected', current);
      cell.querySelector('button')?.setAttribute('aria-pressed', String(current));
    });
    panels.forEach((panel, i) => {
      panel.hidden = i !== index;
      panel.setAttribute('role', 'tabpanel');
      panel.setAttribute('aria-labelledby', tabs[i].id);
      if (i !== index) panel.querySelectorAll('audio').forEach(audio => audio.pause());
      tabs[i].setAttribute('aria-selected', String(i === index));
      tabs[i].tabIndex = i === index ? 0 : -1;
    });
  };
  tabs.forEach((tab, index) => {
    tab.addEventListener('click', () => select(index));
    tab.addEventListener('keydown', event => {
      let next;
      if (event.key === 'ArrowRight') next = (index + 1) % tabs.length;
      else if (event.key === 'ArrowLeft') next = (index + tabs.length - 1) % tabs.length;
      else if (event.key === 'Home') next = 0;
      else if (event.key === 'End') next = tabs.length - 1;
      else return;
      event.preventDefault();
      select(next);
      tabs[next].focus();
    });
  });
  example.querySelectorAll('.call-scores th[data-call]').forEach(header => {
    const index = Number(header.getAttribute('data-call'));
    if (!tabs[index]) return;
    const button = document.createElement('button');
    button.type = 'button';
    button.setAttribute('aria-controls', panels[index].id);
    button.setAttribute('aria-label', tabs[index].textContent);
    button.append(...header.childNodes);
    button.addEventListener('click', () => select(index));
    header.append(button);
  });
  select(0);
  tablist.hidden = false;
  example.setAttribute('data-enhanced', '');
  // Fit the article frame to tabs, expanded assessments and viewport changes.
  const reportHeight = () => {
    if (window.parent === window) return;
    window.parent.postMessage({
      viewer: example.getAttribute('data-listening-example') + '-comparison',
      type: 'audio-perception-viewer-resize',
      height: Math.ceil(example.getBoundingClientRect().height),
    }, '*');
  };
  new ResizeObserver(reportHeight).observe(example);
  window.addEventListener('load', reportHeight);
  window.addEventListener('message', event => {
    if (event.source === window.parent &&
        event.data?.type === 'audio-perception-request-resize') reportHeight();
  });
  reportHeight();
});
