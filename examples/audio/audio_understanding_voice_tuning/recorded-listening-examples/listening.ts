// Enhance the recorded examples without hiding the static fallback until ready.
document.querySelectorAll<HTMLElement>('[data-listening-example]').forEach(example => {
  const tablist = example.querySelector<HTMLElement>('[role="tablist"]');
  const tabs = Array.from(tablist.querySelectorAll<HTMLElement>('[role="tab"]'));
  const panels = Array.from(example.querySelectorAll<HTMLElement>('[data-listening-panel]'));
  const scoreCells = example.querySelectorAll<HTMLElement>('.call-scores [data-call]');
  const select = (index: number) => {
    scoreCells.forEach(cell => {
      const current = Number(cell.dataset.call) === index;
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
  example.querySelectorAll<HTMLElement>('.call-scores th[data-call]').forEach(header => {
    const index = Number(header.dataset.call);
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
      viewer: example.dataset.listeningExample + '-comparison',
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
