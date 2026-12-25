const audio = document.querySelector('audio');
document.querySelector('ol').addEventListener('click', async (event) => {
  const button = (event.target as Element).closest<HTMLButtonElement>('button[data-ms]');
  if (!button) return;
  audio.currentTime = Number(button.dataset.ms) / 1000;
  try { await audio.play(); } catch (error) {
    if (!(error instanceof Error && error.name === 'AbortError')) document.querySelector('#status').textContent = 'Use the audio controls to start playback.';
  }
});
