"""Compact Jupyter audio and API event timeline, without captions."""

from __future__ import annotations

import asyncio
from collections import deque
from html import escape
import time

import ipywidgets as widgets

from live_client import LiveSession


class LiveSessionPanel:
    """One panel per session. Display updates never run inside audio callbacks.

    LiveConversationControls owns the Start and Stop buttons.
    ``close()`` only finishes display updates; it does not stop audio.
    """

    UPDATE_SECONDS = 0.1
    WINDOW_SECONDS = 30
    HISTORY_LENGTH = 320

    def __init__(self, session: LiveSession) -> None:
        self.session = session
        self._task = None
        self._starting = False
        self._stopping = False
        self._last_history_at = float("-inf")
        self._elapsed = 0.0
        self._finished = False
        self._history = {
            channel: deque(maxlen=self.HISTORY_LENGTH)
            for channel in ("input", "output")
        }
        self.status = widgets.HTML()
        self.timeline = widgets.HTML()
        self.widget = widgets.VBox([
            self.status, self.timeline,
        ], layout=widgets.Layout(width="100%", max_width="980px"))
        self.refresh()

    async def start(self) -> None:
        if self._task is not None:
            raise RuntimeError('Create a new LiveSessionPanel to start another session.')
        self._starting = True
        self.refresh()
        self._task = asyncio.create_task(self._watch(), name="gpt-live-panel")
        try:
            await self.session.start()
        except BaseException:
            self._starting = False
            await self.close()
            raise
        self._starting = False
        self.refresh()

    async def _watch(self) -> None:
        while True:
            self.refresh()
            if self.session.state in {"stopped", "failed"} and not self._starting:
                return
            await asyncio.sleep(self.UPDATE_SECONDS)

    async def stop(self) -> dict:
        self._stopping = True
        self.refresh()
        try:
            return await self.session.stop()
        finally:
            await self.close()

    async def close(self) -> None:
        """Finish updates and leave the final timeline visible."""
        if self._task is not None:
            if not self._task.done():
                self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self.refresh()

    def _header(self, audio_ok: bool, input_meter: dict | None = None) -> tuple[str, str, str]:
        session = self.session
        if session.state == "failed":
            if (getattr(session, "last_api_error", None) or {}).get("code") == "decision_failed":
                detail = 'The input classification API could not produce a result. Click "Start Conversation" to start a new session.'
                return "#a52424", 'Input guardrail check failed — conversation stopped', (
                    detail + "\n" + (session.last_error or ""))
            return "#a52424", 'Connection error — microphone input stopped', session.last_error or ""
        if session.state == "stopped":
            reason = 'The session time limit was reached.' if session.stop_reason == "max_duration" else ""
            confirmed = 'The server confirmed that the session has ended.' if session.close_confirmed else ""
            if session.stop_reason == "cancelled":
                reason = 'Session startup or execution was cancelled.'
            detail = " ".join(part for part in (reason, confirmed) if part)
            return "#526374", 'Stopped', detail
        if self._stopping or session.state == "stopping":
            return "#8b5b10", 'Stopping…', ""
        if self._starting or session.state == "starting":
            return "#8b5b10", 'Connecting…', ""
        if session.state == "running":
            if session.audio is None:
                return "#8b5b10", 'Connected — local microphone is not in use', ""
            if not audio_ok:
                return "#a52424", 'Check your audio devices', session.audio.error or ""
            if not session.sent_audio_bytes:
                return "#8b5b10", 'Connected — checking microphone transmission…', ""
            if input_meter is not None and not input_meter.get("has_activity"):
                sent_seconds = session.sent_audio_bytes / (session.config.sample_rate * 2)
                if sent_seconds >= 5 and input_meter.get("has_signal") is False:
                    return "#8b5b10", 'Connected — microphone input is silent', (
                        'Check the selected microphone, input volume, and microphone permissions for the app running Jupyter.'
                    )
                return "#8b5b10", 'Connected', ''
            return "#216238", 'Connected', ""
        return "#526374", 'Not connected', ""

    def refresh(self) -> None:
        session = self.session
        audio = session.audio
        audio_ok = audio is not None and audio.running and not audio.error
        live = session.state == "running" and audio_ok and not self._stopping
        meters = audio.activity_snapshot() if audio is not None else {}
        snapshot = session.timeline_snapshot()
        if not self._finished:
            self._elapsed = max(0.0, snapshot["elapsed_seconds"])
            self._finished = session.state in {"stopped", "failed"}
        now = time.monotonic()
        if live and now - self._last_history_at >= self.UPDATE_SECONDS * 0.9:
            self._last_history_at = now
            for channel in self._history:
                meter = meters.get(channel, {})
                self._history[channel].append((self._elapsed, meter.get("level", 0.0)))
        color, title, detail = self._header(audio_ok, meters.get("input"))
        self.status.value = (
            '<div role="status" aria-live="polite" style="padding:4px 0;'
            'font-family:system-ui,sans-serif;font-size:13px">'
            f'<span style="color:{color}">● {escape(title)}</span>'
            f'<span style="float:right;color:#64748b;font-variant-numeric:tabular-nums">'
            f'{self._clock(self._elapsed)}</span>'
            + (f'<div style="color:#64748b;white-space:pre-wrap">{escape(detail)}</div>'
               if detail else '') + '</div>'
        )
        self.timeline.value = self._render_timeline(meters, live, snapshot["events"])

    @staticmethod
    def _clock(seconds: float) -> str:
        seconds = max(0, int(seconds))
        return f"{seconds // 60}:{seconds % 60:02d}"

    def _render_timeline(self, meters: dict, live: bool, events: list[dict]) -> str:
        # A fixed, rolling window keeps both audio lanes on the same scale.
        # Levels are sampled locally: the AI lane follows playback, not receipt.
        left, right = 112, 964
        end = max(self.WINDOW_SECONDS, self._elapsed)
        start = end - self.WINDOW_SECONDS
        scale = (right - left) / self.WINDOW_SECONDS

        def x(at):
            return left + (at - start) * scale

        parts = [
            '<div style="overflow-x:auto;font-family:system-ui,sans-serif">',
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 980 284" '
            'role="img" aria-label="User audio, API events, and AI audio timeline" '
            'style="display:block;width:100%;min-width:680px">',
            '<rect width="980" height="284" fill="white"/>',
        ]
        for at in range(int(start // 5) * 5, int(end) + 1, 5):
            if at < start:
                continue
            pos = x(at)
            anchor = 'start' if pos < left + 20 else 'end' if pos > right - 20 else 'middle'
            parts.append(
                f'<text x="{pos:.1f}" y="20" text-anchor="{anchor}" '
                f'fill="#71808b" font-size="11">{self._clock(at)}</text>'
                f'<path d="M{pos:.1f} 36V282" stroke="#f1f4f5"/>'
            )
        for y in (36, 112, 208, 282):
            parts.append(f'<path d="M0 {y}H980" stroke="#e1e7ea"/>')
        for channel, name, center, color in (
            ("input", "User", 74, "#479b91"),
            ("output", "AI", 246, "#c67b61"),
        ):
            active = live and meters.get(channel, {}).get("active", False)
            label = 'Speaking' if active else 'Stopped' if self._finished else 'Quiet'
            parts.extend([
                f'<text x="12" y="{center - 4}" fill="#26343c" '
                f'font-size="13" font-weight="600">{name}</text>',
                f'<text x="12" y="{center + 14}" fill="{color if active else "#71808b"}" '
                f'font-size="11" font-weight="{600 if active else 400}">{label}</text>',
                f'<path d="M{left} {center}H{right}" stroke="{color}" '
                'stroke-opacity="0.3" stroke-dasharray="1 2"/>',
            ])
            if active:
                parts.append(f'<circle cx="94" cy="{center - 8}" r="4" fill="{color}"/>')
            for at, level in self._history[channel]:
                if not start <= at <= end or level <= 0:
                    continue
                pos = x(at)
                height = max(1, min(1.0, level) * 26)
                parts.append(
                    f'<path d="M{pos:.1f} {center - 32}V{center + 32}" '
                    f'stroke="{color}" stroke-opacity="0.08" stroke-width="2.5"/>'
                    f'<path d="M{pos:.1f} {center - height:.1f}V{center + height:.1f}" '
                    f'stroke="{color}" stroke-width="1.7"/>'
                )
        parts.append('<text x="12" y="151" fill="#26343c" font-size="13" '
                     'font-weight="600">Events</text>')
        visible = [event for event in events
                   if start <= event["local_elapsed_seconds"] <= self._elapsed]
        # Prefer recent labels; keep every marker and expose all names in an
        # expandable list when a burst cannot fit without overlapping labels.
        occupied = [[] for _ in range(4)]
        hidden = 0
        for event in reversed(visible):
            name = escape(event["type"])
            at = event["local_elapsed_seconds"]
            pos = x(at)
            width = len(event["type"]) * 7.1 + 12
            label_x = pos + 8 if pos + width + 8 <= right else pos - width
            label_x = max(left, label_x)
            a, b = min(pos - 4, label_x), max(pos + 4, label_x + width)
            row = next((i for i, spans in enumerate(occupied)
                        if all(b + 10 <= lo or a >= hi + 10 for lo, hi in spans)), None)
            tooltip = escape(f'{at:.2f}s · {event["type"]}')
            if row is None:
                hidden += 1
                parts.append(f'<circle cx="{pos:.1f}" cy="202" r="2.5" '
                             f'fill="#a16d25"><title>{tooltip}</title></circle>')
                continue
            occupied[row].append((a, b))
            y = 129 + row * 21
            parts.append(
                f'<g><title>{tooltip}</title><circle cx="{pos:.1f}" cy="{y}" '
                f'r="3.5" fill="#a16d25"/>'
                f'<text x="{label_x:.1f}" y="{y + 4}" fill="#95651f" '
                f'font-family="ui-monospace,monospace" font-size="11.5">{name}</text></g>'
            )
        if not visible:
            parts.append(f'<text x="{left + 12}" y="163" fill="#89949c" '
                         'font-size="11">No events</text>')
        if self._elapsed >= start:
            pos = x(min(self._elapsed, end))
            parts.append(f'<path d="M{pos:.1f} 31V282" stroke="#37474f" '
                         'stroke-opacity="0.45"/>')
        parts.append('</svg>')
        if hidden:
            items = ''.join(
                '<div style="display:flex;gap:12px;padding:2px 0">'
                f'<span style="color:#71808b;min-width:48px">{event["local_elapsed_seconds"]:.2f}s</span>'
                f'<code>{escape(event["type"])}</code></div>' for event in visible
            )
            parts.append(
                '<details style="font-size:11px;color:#526374;margin:4px 0">'
                f'<summary style="cursor:pointer">All events ({len(visible)})</summary>'
                f'<div style="max-height:140px;overflow:auto;padding:4px 12px">{items}</div></details>'
            )
        parts.append('</div>')
        return ''.join(parts)


class LiveConversationControls:
    """Keep start, stop, and live feedback in one notebook output.

    Construct on the notebook's event loop. ``make_session()`` reads current
    notebook settings only when Start is clicked; displaying controls is inert.
    Reuse this object when its cell is rerun, including during a conversation.
    """

    def __init__(self, make_session) -> None:
        self.make_session = make_session
        self.panel = None
        self._loop = asyncio.get_running_loop()
        self._start_task = None
        self._stop_task = None
        self._watch_task = None
        self.start_button = widgets.Button(
            description='Start Conversation', icon="play", button_style="success",
            layout=widgets.Layout(width="170px"),
        )
        self.stop_button = widgets.Button(
            description='Stop', icon="stop", button_style="danger",
            disabled=True, layout=widgets.Layout(width="120px", margin="0 0 0 10px"),
        )
        self.hint = widgets.HTML()
        self.error = widgets.HTML()
        self.content = widgets.VBox()
        self.widget = widgets.VBox([
            widgets.HBox([self.start_button, self.stop_button],
                         layout=widgets.Layout(margin="10px 0")),
            self.hint, self.error, self.content,
        ], layout=widgets.Layout(width="100%", max_width="980px"))
        self.start_button.on_click(self._on_start)
        self.stop_button.on_click(self._on_stop)
        self.refresh()

    @staticmethod
    def _pending(task) -> bool:
        return task is not None and not task.done()

    def refresh(self, *, stop_finished: bool = False) -> None:
        state = self.panel.session.state if self.panel else "idle"
        starting = self._pending(self._start_task)
        stopping = (self._pending(self._stop_task) and not stop_finished) or state == "stopping"
        active = state in {"starting", "running", "stopping"}
        self.start_button.disabled = active or starting or stopping
        self.stop_button.disabled = stopping or not (active or starting)
        if stopping:
            text = 'Stopping…'
        elif starting:
            text = 'Connecting…'
        else:
            text = ''
        self.hint.value = (
            f'<div role="status" aria-live="polite">{escape(text)}</div>' if text else ''
        )

    def _on_start(self, _button) -> None:
        self._loop.call_soon_threadsafe(self._schedule_start)

    def _on_stop(self, _button) -> None:
        self._loop.call_soon_threadsafe(self._schedule_stop)

    def _schedule_start(self) -> None:
        if self.start_button.disabled:
            return
        self._start_task = asyncio.create_task(self._start(), name="gpt-live-controls-start")
        self._start_task.add_done_callback(lambda _task: self.refresh())
        self.refresh()

    def _schedule_stop(self) -> None:
        if self.stop_button.disabled:
            return
        self._stop_task = asyncio.create_task(self.stop(), name="gpt-live-controls-stop")
        self._stop_task.add_done_callback(lambda _task: self.refresh())
        self.refresh()

    async def _start(self) -> None:
        self.error.value = ""
        try:
            if self.panel is not None:
                await self.panel.close()
            if self._watch_task is not None:
                await self._watch_task
            self.panel = LiveSessionPanel(self.make_session())
            self.content.children = [self.panel.widget]
            await self.panel.start()
            self._watch_task = asyncio.create_task(self._watch(), name="gpt-live-controls-watch")
        except Exception as exc:
            self.error.value = (
                '<div role="alert" style="color:#a52424">Could not start the conversation. '
                f'{escape(str(exc))} '
                'Check your settings and click "Start Conversation" to try again.</div>'
            )

    async def _watch(self) -> None:
        await asyncio.gather(self.panel._task, return_exceptions=True)
        self.refresh()

    async def stop(self) -> None:
        if self._pending(self._start_task):
            self._start_task.cancel()
            await asyncio.gather(self._start_task, return_exceptions=True)
        if self.panel is not None:
            await self.panel.stop()
        if self._watch_task is not None:
            await self._watch_task
        # A task is marked done only after returning; expose the final UI now.
        self.refresh(stop_finished=True)
