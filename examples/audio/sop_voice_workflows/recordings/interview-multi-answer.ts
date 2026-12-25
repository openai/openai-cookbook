const audio = document.querySelector('audio');
const message = document.getElementById('error');
const rows = Array.from(document.querySelectorAll<HTMLLIElement>('li[data-ms]'));
for (const row of rows) {
  row.querySelector('button').addEventListener('click', () => {
    audio.currentTime = Number(row.dataset.ms) / 1000;
    audio.play().catch(error => {
      if (error.name === 'AbortError') return;
      message.textContent = 'Use the audio controls to start the recording.';
      message.hidden = false;
    });
  });
}
audio.addEventListener('playing', () => { message.hidden = true; });
audio.addEventListener('timeupdate', () => {
  const active = rows.findLast(row => Number(row.dataset.ms) <= audio.currentTime * 1000);
  for (const row of rows) {
    if (row === active) row.setAttribute('aria-current', 'time');
    else row.removeAttribute('aria-current');
  }
});
