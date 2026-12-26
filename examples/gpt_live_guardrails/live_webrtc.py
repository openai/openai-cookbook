"""WebRTC media tracks and a data channel for every GPT-Live session.

The HTTP request starts the session. The data channel carries control events,
never session.start or PCM. Guarded output is drained here without playback;
the caller receives its timestamped audio separately over Sideband.
"""
from __future__ import annotations

import asyncio
import base64
from fractions import Fraction
import json
import time


class WebRTCConnection:
    def __init__(self, config, api_key, *, receive_audio=True):
        self.config, self.api_key = config, api_key
        self.receive_audio = receive_audio
        self.pc = self.channel = self.microphone = None
        self.events = asyncio.Queue(maxsize=512)
        self.media_tasks = set()
        self.closing = self.server_closed = False
        self.failure = None

    def _fail(self, error):
        if self.closing or self.server_closed or self.failure is not None:
            return
        self.failure = error
        # A failed connection must not release queued, potentially stale media.
        while not self.events.empty():
            self.events.get_nowait()
        self.events.put_nowait(error)

    def _emit(self, event):
        if self.closing or self.failure is not None:
            return
        try:
            self.events.put_nowait(json.dumps(event, ensure_ascii=False))
            if event.get("type") == "session.closed":
                self.server_closed = True
        except asyncio.QueueFull:
            self._fail(RuntimeError('The WebRTC receive queue is full.'))

    async def __aenter__(self):
        # Optional imports keep diagnostics and offline fixtures usable before setup.
        from aiortc import AudioStreamTrack, RTCConfiguration, RTCPeerConnection, RTCSessionDescription
        import av
        import httpx

        rate = self.config.sample_rate

        class MicrophoneTrack(AudioStreamTrack):
            def __init__(self):
                super().__init__()
                self.buffer = bytearray()
                self.samples = 0
                self.deadline = None

            def append(self, pcm):
                if len(self.buffer) + len(pcm) > rate * 2 * 3:
                    raise RuntimeError('The WebRTC microphone send queue is full.')
                self.buffer.extend(pcm)

            async def recv(self):
                now = time.monotonic()
                if self.deadline is None or now - self.deadline > .1:
                    self.deadline = now
                await asyncio.sleep(max(0, self.deadline - now))
                self.deadline += .02
                count = rate // 50
                pcm = bytes(self.buffer[:count * 2])
                del self.buffer[:count * 2]
                frame = av.AudioFrame(format="s16", layout="mono", samples=count)
                frame.planes[0].update(pcm.ljust(count * 2, b"\0"))
                frame.sample_rate, frame.pts = rate, self.samples
                frame.time_base = Fraction(1, rate)
                self.samples += count
                return frame

        # OpenAI supplies the remote ICE candidates. Avoid an unrelated STUN server.
        self.pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        self.microphone = MicrophoneTrack()
        self.pc.addTrack(self.microphone)
        self.channel = self.pc.createDataChannel("oai-events")

        @self.channel.on("message")
        def message(raw):
            try:
                self._emit(json.loads(raw))
            except Exception as exc:
                self._fail(exc)

        @self.channel.on("close")
        def channel_closed():
            self._fail(RuntimeError('The WebRTC data connection closed before session.closed.'))

        @self.pc.on("connectionstatechange")
        async def state_changed():
            if self.pc.connectionState in {"failed", "closed"}:
                self._fail(RuntimeError('The WebRTC connection closed: ' + self.pc.connectionState))

        @self.pc.on("track")
        def track_received(track):
            task = asyncio.create_task(self._read_audio(track), name="gpt-live-webrtc-audio")
            self.media_tasks.add(task)
            task.add_done_callback(self.media_tasks.discard)

        stage = 'WebRTC session creation'
        try:
            async with asyncio.timeout(self.config.startup_timeout_seconds):
                await self.pc.setLocalDescription(await self.pc.createOffer())
                async with httpx.AsyncClient(timeout=self.config.startup_timeout_seconds) as client:
                    response = await client.post(
                        "https://api.openai.com/v1/live/sessions",
                        headers={"Authorization": "Bearer " + self.api_key},
                        json={"session": self.config.session_payload(),
                              "transport": {"type": "webrtc", "sdp": self.pc.localDescription.sdp}},
                    )
                if response.status_code != 201:
                    detail = response.text[:1000]
                    request_id = response.headers.get("x-request-id", 'none')
                    raise RuntimeError(f'HTTP {response.status_code} (request_id={request_id}): {detail}')
                result = response.json()
                self.session_id = result["session"]["id"]
                stage = 'WebRTC SDP configuration'
                await self.pc.setRemoteDescription(
                    RTCSessionDescription(sdp=result["transport"]["sdp"], type="answer"))
            return self
        except BaseException as exc:
            await self.__aexit__(None, None, None)
            if isinstance(exc, Exception):
                raise RuntimeError(f'{stage}: {type(exc).__name__}: {exc}') from None
            raise

    async def _read_audio(self, track):
        import av
        from aiortc.mediastreams import MediaStreamError
        resampler = av.AudioResampler(format="s16", layout="mono", rate=self.config.sample_rate)
        try:
            while True:
                frame = await track.recv()
                if not self.receive_audio:
                    continue  # Never expose unchecked RTC media to the output gate/player.
                for converted in resampler.resample(frame):
                    pcm = bytes(converted.planes[0])[:converted.samples * 2]
                    self._emit({"type": "session.output_audio.delta",
                                "delta": base64.b64encode(pcm).decode("ascii")})
        except MediaStreamError:
            self._fail(RuntimeError('The WebRTC audio track ended.'))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._fail(exc)

    async def send_pcm(self, pcm):
        if self.failure is not None:
            raise self.failure
        self.microphone.append(pcm)

    async def send(self, raw):
        if json.loads(raw).get("type") in {"session.start", "session.input_audio.append"}:
            raise ValueError('Use HTTP to start WebRTC and a media track for audio input.')
        if self.channel.readyState != "open":
            raise RuntimeError('The WebRTC data connection is not open.')
        self.channel.send(raw)

    async def recv(self):
        event = await self.events.get()
        if isinstance(event, Exception):
            raise event
        return event

    def __aiter__(self):
        return self

    async def __anext__(self):
        return await self.recv()

    async def __aexit__(self, *args):
        self.closing = True
        if self.microphone is not None:
            self.microphone.stop()
            self.microphone.buffer.clear()
        tasks = list(self.media_tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self.pc is not None:
            await self.pc.close()
        self.api_key = ""


connect = WebRTCConnection
