"""Wait briefly for captions, check known ranges, and release uncaptained audio."""
from collections import deque
import math
import time


class VerifiedOutput:
    def __init__(self, sample_rate=24000, *, transcript_wait_seconds, clock=time.monotonic):
        if (isinstance(transcript_wait_seconds, bool)
                or not isinstance(transcript_wait_seconds, (int, float))
                or not math.isfinite(transcript_wait_seconds) or transcript_wait_seconds < 0):
            raise ValueError('Set OUTPUT_TRANSCRIPT_WAIT_SECONDS to a finite, nonnegative number of seconds.')
        self.rate = sample_rate
        self.transcript_wait_seconds = transcript_wait_seconds
        self.clock = clock
        self.texts = deque()
        self.audio = deque()
        self.units = 0
        self.last_text_end = self.last_audio_end = -1
        self.floor = 0

    def clear(self):
        self.floor = max(self.floor, self.last_audio_end, self.last_text_end)
        self.texts.clear()
        self.audio.clear()
        self.units = 0

    @staticmethod
    def interval(event):
        start, end = event.get('start_ms'), event.get('end_ms')
        if (type(start) is not int or type(end) is not int or start < 0 or end <= start):
            raise RuntimeError('Verified output requires valid start_ms/end_ms timestamps.')
        return start, end

    def add_text(self, event):
        start, end = self.interval(event)
        if start < self.last_text_end:
            raise RuntimeError('Output transcript timestamps are out of order or overlap.')
        self.last_text_end = end
        self.units += len(event['delta'])
        self.texts.append([start, end, event['delta'], self.units, False])
        if len(self.texts) > 1024:
            raise RuntimeError('The pending transcript buffer limit was exceeded.')

    def approve(self, detector):
        for entry in self.texts:
            entry[4] = entry[3] <= detector.safe_source_offset

    def add_audio(self, pcm, event):
        if not pcm:
            return
        start, end = self.interval(event)
        if len(pcm) != (end - start) * self.rate // 1000 * 2:
            raise RuntimeError('Audio timestamps do not match the PCM length.')
        if start < self.last_audio_end:
            raise RuntimeError('Output audio timestamps are out of order or overlap.')
        self.last_audio_end = end
        if end > self.floor:
            if start < self.floor:
                pcm = pcm[(self.floor-start)*self.rate//1000*2:]
                start = self.floor
            payload = pcm if any(pcm) else None
            # Non-silent chunks keep their own arrival deadlines.
            self.audio.append((start, end, payload, self.clock() + self.transcript_wait_seconds))
        if sum(len(item[2]) for item in self.audio if item[2] is not None) > self.rate * 2 * 10:
            raise RuntimeError('More than 10 seconds of unverified audio are buffered.')

    def _consume_audio(self, end):
        self.floor = max(self.floor, end)
        while self.audio and self.audio[0][1] <= end:
            self.audio.popleft()
        if self.audio and self.audio[0][0] < end:
            a, b, pcm, deadline = self.audio.popleft()
            self.audio.appendleft((end, b, None if pcm is None else pcm[(end-a)*self.rate//1000*2:], deadline))

    def next_release_delay(self):
        """Next uncaptained head chunk deadline, or None while waiting on a check."""
        if not self.audio:
            return None
        start, _, pcm, deadline = self.audio[0]
        if pcm is None:
            return 0
        if self.texts and self.texts[0][0] <= start:
            return None
        return max(0, deadline - self.clock())

    def drain(self, session):
        while True:
            # After the arrival grace period, uncaptained audio may pass unchanged.
            # Known transcript ranges still wait for approval regardless of age.
            if self.audio:
                a, b, pcm, deadline = self.audio[0]
                # Exact silence cannot speak unchecked text: pass it immediately,
                # while retaining any overlapping caption for its own check.
                stop = min(b, self.texts[0][0]) if self.texts and pcm is not None else b
                count = max(0, (stop-a)*self.rate//1000*2)
                if count:
                    if pcm is not None and self.clock() < deadline:
                        return
                    session.publish_verified_output(
                        '', bytes(count) if pcm is None else pcm[:count], checked=False)
                    self._consume_audio(stop)
                    continue
            if not self.texts or not self.texts[0][4]:
                return
            start, end, text, _, _ = self.texts[0]
            # Audio is ordered: everything before floor has already been played,
            # discarded, or proved missing by a later audio delta. A late caption
            # is still checked, but must not wait for or replay that retired audio.
            position = max(start, min(self.floor, end))
            if self.audio and self.audio[0][0] < position:
                # Preserve the order of retained audio.
                return
            chunks = []
            for a, b, pcm, _ in self.audio:
                if position == end:
                    break
                if a > position:
                    # Only a later AUDIO delta proves this gap: captions and
                    # elapsed time cannot establish that audio will never arrive.
                    position = min(a, end)
                    if position == end:
                        break
                stop = min(b, end)
                chunks.append(bytes((stop-position)*self.rate//1000*2) if pcm is None else
                              pcm[:(stop-position)*self.rate//1000*2])
                position = stop
            if position == start:
                return
            session.publish_verified_output(text, b''.join(chunks))
            if position == end:
                self.texts.popleft()
            else:
                # Stream the approved part now; retain the rest of this same
                # approval and publish its caption only once. The next caption
                # keeps its own approval gate, even if it immediately follows a gap.
                self.texts[0][0] = position
                self.texts[0][2] = ''
            self._consume_audio(position)
