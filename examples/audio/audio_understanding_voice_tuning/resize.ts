(() => {
  const frames = new Map(['hindi-comparison', 'spanish-comparison', 'arabic-comparison']
    .map(id => [id, document.getElementById(id) as HTMLIFrameElement | null]));
  window.addEventListener('message', event => {
    const frame = frames.get(event.data?.viewer);
    if (!frame || event.source !== frame.contentWindow ||
        event.data?.type !== 'audio-perception-viewer-resize') return;
    const height = event.data.height;
    if (!Number.isFinite(height) || height < 100 || height > 30000) return;
    const style = getComputedStyle(frame);
    const borders = style.boxSizing === 'border-box'
      ? parseFloat(style.borderTopWidth) + parseFloat(style.borderBottomWidth)
      : 0;
    frame.style.height = Math.ceil(height + borders) + 'px';
  });
  frames.forEach(frame => {
    if (!frame) return;
    const requestHeight = () => frame.contentWindow.postMessage(
      {type: 'audio-perception-request-resize'}, '*');
    frame.addEventListener('load', requestHeight);
    requestHeight();
  });
})();
