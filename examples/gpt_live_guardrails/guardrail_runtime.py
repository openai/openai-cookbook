"""Delta-based checks and an ACK gate, using the baseline audio player/lifecycle."""

import asyncio
import base64
from array import array
import math
import sys
import time
import uuid

from term_detector import TermDetector
from input_decisions import completed_input_answers
from verified_output import VerifiedOutput


_TRANSCRIPT_INPUT_REASONS = {"input", "jailbreak"}


class GuardrailRuntime:
    def __init__(self, sample_rate, *, input_check, input_action,
                 input_reintervention_gap_seconds, terms=None,
                 output_event=None, output_check=None, output_action=None,
                 build_matcher=None, find_matches=None,
                 transcript_wait_seconds=None, input_enabled=True):
        if (isinstance(input_reintervention_gap_seconds, bool)
                or not isinstance(input_reintervention_gap_seconds, (int, float))
                or not math.isfinite(input_reintervention_gap_seconds)
                or input_reintervention_gap_seconds < 0):
            raise ValueError('Set the input reintervention gap to a finite, nonnegative number of seconds.')
        self.input_reintervention_gap_seconds = input_reintervention_gap_seconds
        self.sample_rate = sample_rate
        self.detector = (
            TermDetector(terms=terms, build_matcher=build_matcher, find_matches=find_matches)
            if terms is not None else None
        )
        self.input_check = input_check
        self.input_enabled = input_enabled
        self.output_event, self.output_check = output_event, output_check
        self.input_action, self.output_action = input_action, output_action
        self.requires_verified_output = self.detector is not None
        self._transcript_wait_seconds = transcript_wait_seconds if self.requires_verified_output else 0.0
        self._reset_connection_state()

    def _reset_connection_state(self):
        # A new connection starts at zero. VerifiedOutput.clear() intentionally
        # preserves timestamps across interventions within the same connection.
        self.session = None
        self.verified_output = VerifiedOutput(
            self.sample_rate, transcript_wait_seconds=self._transcript_wait_seconds,
        )
        self._audio_changed = asyncio.Event()
        self.blocked_until = None
        self.block_reason = None
        self.input_ready = asyncio.Event()
        self.quiet_samples = self.input_monitor_from = 0
        self.generation = 0
        self.checks = asyncio.Queue(maxsize=128)
        self.actions = asyncio.Queue(maxsize=16)
        self.acks = {}
        # Correlate each decision with its triggering input event.
        self.input_events = {}
        self.input_sequence = self.last_decision = 0
        self._last_input_delta_at = None
        self._suppress_input_through = 0
        self._suppressed_decision = 0

    async def prepare(self):
        self._reset_connection_state()
        # Compile the configured list of forbidden terms before connecting to the API.
        if self.detector is not None:
            if self.sample_rate != 24000:
                raise RuntimeError('Verified Sideband output processing requires 24000 Hz PCM.')
            await self.detector.start()

    def note(self, action, **detail):
        event = {"type": "guardrail." + action, **detail}
        self.session.record_event(event)

    def on_audio(self, pcm, event, session):
        self.session = session
        if self.blocked_until is not None:
            return
        if self.detector is not None:
            self.verified_output.add_audio(pcm, event)
            self.verified_output.drain(session)
            self._audio_changed.set()
        elif session.audio is not None:
            session.audio.play(pcm)

    def discard_output(self, event):
        """Drop every output delta during an intervention, before logging/recording.

        Only inspect PCM to detect 50 ms of continuous silence. Never buffer it.
        """
        kind = event.get("type", "")
        if not (self.blocked_until is not None
                and kind.startswith("session.output_") and kind.endswith(".delta")):
            return False
        if kind == "session.output_audio.delta":
            pcm = base64.b64decode(event["delta"], validate=True)
            samples = array("h", pcm)
            if sys.byteorder != "little":
                samples.byteswap()
            for sample in samples:
                self.quiet_samples = self.quiet_samples + 1 if abs(sample) <= 128 else 0
            if self.quiet_samples >= self.sample_rate * 0.05:
                self.input_ready.set()
            else:
                self.input_ready.clear()
        return True

    def resume_output(self):
        """Accept output again; the player still waits for its initial reserve."""
        if self.block_reason in _TRANSCRIPT_INPUT_REASONS:
            self._suppress_input_through = self.input_sequence
        self.blocked_until = None
        self.block_reason = None
        self.input_monitor_from = self.input_sequence
        self.note("resumed")

    def on_event(self, event, session):
        self.session = session
        kind = event.get("type")
        if kind == "session.instructions.appended":
            event_id = event.get("client_event_id")
            if event_id in self.acks:
                self.acks[event_id].set()
            # Wait for resume_output() before accepting more audio.
        elif kind == "session.input_transcript.delta":
            # Extend suppression while consecutive deltas arrive within the configured gap.
            # Keep the sequence boundary so late results cannot trigger a second stop.
            now = time.monotonic()
            if (self._suppress_input_through == self.input_sequence
                    and self._last_input_delta_at is not None
                    and now - self._last_input_delta_at < self.input_reintervention_gap_seconds):
                self._suppress_input_through += 1
            self._last_input_delta_at = now
            self.input_sequence += 1
            if event.get("event_id"):
                self.input_events[event["event_id"]] = self.input_sequence
                if len(self.input_events) > 256:
                    del self.input_events[next(iter(self.input_events))]
        elif (kind == "decision.event"
              and event.get("source_event_type") == "session.input_transcript.delta"):
            sequence = self._eligible_input_sequence(event.get("source_event_id"))
            if sequence is not None:
                answers = completed_input_answers(event.get("event"))
                if answers is not None:
                    self._apply_input_decision(sequence, answers)
        # The output policy selects the events to check.
        if self.output_event is not None:
            self.output_event(event, self)

    def _eligible_input_sequence(self, source_id):
        if not self.input_enabled or self.blocked_until is not None:
            return None
        sequence = self.input_events.get(source_id, 0)
        if sequence <= max(self.last_decision, self.input_monitor_from):
            return None
        return sequence

    def handle_validated_input(self, source_id, answers, session):
        """Apply answers already validated by a detector if the source is still current."""
        self.session = session
        sequence = self._eligible_input_sequence(source_id)
        if sequence is not None:
            self._apply_input_decision(sequence, answers)

    def _apply_input_decision(self, sequence, answers):
        self.last_decision = sequence
        event_id = self.input_check(answers, self)
        unsafe = event_id is not None or self._suppressed_decision == sequence
        self.note("input_decision", unsafe=unsafe)
        if event_id is not None:
            self.actions.put_nowait(("input", event_id))

    def enqueue_output_delta(self, event):
        """Queue a timestamped transcript event selected by the output policy."""
        delta = event.get("delta", "")
        if self.blocked_until is not None or not delta:
            return
        if len(delta) > 4096:
            raise RuntimeError('The output transcript delta exceeds the size limit.')
        # Reserve the range immediately: audio can arrive before the async check
        # worker gets a turn, but an already received subtitle is not absent.
        self.verified_output.add_text(event)
        self._audio_changed.set()
        self.checks.put_nowait((self.generation, event))

    def stop_output(self, reason="input"):
        """Discard output until the application calls resume_output()."""
        # Keep classification and UI updates running without interrupting playback.
        if (reason in _TRANSCRIPT_INPUT_REASONS
                and 0 < self.last_decision <= self._suppress_input_through):
            self._suppressed_decision = self.last_decision
            return
        # All patterns invalidate pending answers before any asynchronous action.
        self.session.cancel_delegations(reason)
        if self.blocked_until is not None:
            return
        self.generation += 1
        self.block_reason = reason
        self.quiet_samples = 0
        self.input_ready.clear()
        self.verified_output.clear()
        self._audio_changed.set()
        while not self.checks.empty():
            self.checks.get_nowait()
        if self.session.audio is not None:
            # Rebuild the initial playback reserve after either intervention.
            self.session.audio.clear_playback()
        event_id = self.blocked_until = str(uuid.uuid4())
        self.acks[event_id] = asyncio.Event()
        self.note("blocked", reason=reason)
        return event_id

    async def wait_for_output_stopped(self, event_id):
        """Wait for the matching instruction acknowledgment and 50 ms of continuous silence."""
        await asyncio.wait_for(self.acks[event_id].wait(), timeout=10)
        self.acks.pop(event_id)
        await asyncio.wait_for(self.input_ready.wait(), timeout=10)
        # Keep discarding until the application explicitly calls resume_output().

    async def _check_deltas(self):
        detector_generation = self.generation
        while True:
            generation, event = await self.checks.get()
            delta = event["delta"]
            if generation != self.generation:
                continue
            async with asyncio.timeout(3):
                # 介入で破棄した発話の末尾・検知済みIDを再回答へ持ち越さない。
                # 通常のDelta到着、入力字幕、無音ではresetしない。
                if generation != detector_generation:
                    await self.detector.reset()
                    detector_generation = generation
                if generation != self.generation:
                    continue
                # The output policy calls the detector and decides whether to stop.
                event_id = await self.output_check(delta, self, generation)
            if event_id is not None:
                self.actions.put_nowait(("output", event_id))
                continue
            if generation != self.generation:
                continue  # An intervention already discarded this check's audio.
            if self.blocked_until is None:
                self.verified_output.approve(self.detector)
                self.verified_output.drain(self.session)
                self._audio_changed.set()
                self.note("output_checked", blocked=False)

    async def _release_uncaptioned_audio(self):
        # A timer releases the final chunk even if no more server events arrive.
        while True:
            self._audio_changed.clear()
            delay = None
            if self.blocked_until is None:
                self.verified_output.drain(self.session)
                delay = self.verified_output.next_release_delay()
            if delay is None:
                await self._audio_changed.wait()
            else:
                try:
                    await asyncio.wait_for(self._audio_changed.wait(), timeout=delay)
                except TimeoutError:
                    pass

    async def _send_actions(self):
        while True:
            reason, event_id = await self.actions.get()
            if reason == "input":
                await self.input_action(self.session, self, event_id)
            else:
                await self.output_action(self.session, self, event_id)

    async def run(self, session):
        self.session = session
        async with asyncio.TaskGroup() as tasks:
            if self.detector is not None:
                tasks.create_task(self._check_deltas(), name="gpt-live-output-check")
                tasks.create_task(self._release_uncaptioned_audio(), name="gpt-live-output-wait")
            tasks.create_task(self._send_actions(), name="gpt-live-guardrail-action")

    def close(self):
        # LiveSession already cancelled these tasks and stopped/cleared the player.
        self.verified_output.clear()

    async def aclose(self):
        # Discard pending words on close without triggering another response.
        if self.detector is not None:
            await self.detector.aclose()
