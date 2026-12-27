"""Test event sequences and request construction without network access."""

import asyncio
import base64
import io
import os
import unittest
from types import SimpleNamespace as Record
from unittest.mock import AsyncMock, MagicMock, patch

import transcribe as demo

TRANSCRIPT = "conversation.item.input_audio_transcription."


def event(kind, **values):
    return Record(type=kind, **values)


def session_updated(model):
    audio = Record(input=Record(transcription=Record(model=model)))
    return event("session.updated", session=Record(audio=audio))


def connection_for(model, item):
    connection = MagicMock()
    connection.__aenter__.return_value = connection
    connection.session.update = AsyncMock()
    connection.input_audio_buffer.append = AsyncMock()
    connection.input_audio_buffer.commit = AsyncMock()
    connection.recv = AsyncMock(
        side_effect=[
            event("session.created"),
            session_updated(model),
            event(TRANSCRIPT + "delta", item_id=item, delta="partial"),
            event("input_audio_buffer.committed", item_id=item),
            event(TRANSCRIPT + "completed", item_id=item, transcript="final"),
        ]
    )
    return connection


def stream_of(*events):
    stream = MagicMock()
    stream.__aiter__.return_value = events
    return stream


def comparison_client():
    client = MagicMock()
    client.__aenter__.return_value = client
    file_stream = stream_of(
        event("transcript.text.delta", delta="draft"),
        event("transcript.text.done", text="final", languages=[]),
    )
    client.audio.transcriptions.create = AsyncMock(
        side_effect=[
            Record(text="final", languages=[Record(code="en")]),
            file_stream,
        ]
    )
    live = connection_for("gpt-live-transcribe", "a")
    committed = connection_for("gpt-transcribe", "b")
    client.realtime.connect.side_effect = [live, committed]
    return client, file_stream, live, committed


class CommandTests(unittest.TestCase):
    def test_public_recording(self):
        wav, pcm = demo.read_recording()
        self.assertTrue(wav.startswith(b"RIFF"))
        self.assertGreater(len(pcm), 4 * 24_000 * 2)
        self.assertLess(len(pcm), 5 * 24_000 * 2)
        self.assertNotEqual(wav, pcm)

    def test_changed_clip_rejected_even_with_key(self):
        with (
            patch("sys.argv", ["transcribe.py", "--live"]),
            patch.dict(os.environ, {"OPENAI_API_KEY": "offline-test"}),
            patch("pathlib.Path.read_bytes", return_value=b"unreviewed audio"),
            patch.object(demo, "AsyncOpenAI") as client,
        ):
            with self.assertRaisesRegex(ValueError, "public recording changed"):
                demo.main()
            client.assert_not_called()

    def test_no_calls_by_default_or_without_key(self):
        with (
            patch.object(demo, "AsyncOpenAI") as client,
            patch("sys.stdout", new_callable=io.StringIO) as output,
            patch("sys.stderr", new_callable=io.StringIO),
            patch.dict(os.environ, {"OPENAI_API_KEY": "offline-test"}),
        ):
            with patch("sys.argv", ["transcribe.py"]):
                demo.main()
            self.assertIn("verified", output.getvalue())
            with (
                patch("sys.argv", ["transcribe.py", "--li"]),
                self.assertRaises(SystemExit),
            ):
                demo.main()
            with (
                patch("sys.argv", ["transcribe.py", "--live"]),
                patch.dict(os.environ, {"OPENAI_API_KEY": " "}),
                self.assertRaises(SystemExit),
            ):
                demo.main()
            client.assert_not_called()

    def test_service_errors_are_redacted(self):
        with (
            patch("sys.argv", ["transcribe.py", "--live"]),
            patch.dict(os.environ, {"OPENAI_API_KEY": "offline-test"}),
            patch.object(demo, "run", side_effect=RuntimeError("sensitive response")),
            self.assertRaises(SystemExit) as caught,
        ):
            demo.main()
        self.assertNotIn("sensitive response", str(caught.exception))


class TranscriptionTests(unittest.IsolatedAsyncioTestCase):
    async def test_four_paths_share_audio_and_keep_final_text(self):
        wav, pcm = demo.read_recording()
        client, file_stream, live, committed = comparison_client()
        with (
            patch.object(demo, "AsyncOpenAI", return_value=client),
            patch("asyncio.sleep", new_callable=AsyncMock) as pause,
        ):
            rows = await demo.run(wav, pcm)

        self.assertEqual(
            list(rows), ["file", "streamed_file", "live", "committed_turn"]
        )
        self.assertEqual([row["text"] for row in rows.values()], ["final"] * 4)
        self.assertEqual([row["deltas"] for row in rows.values()], [0, 1, 1, 1])
        self.assertEqual(
            [row["languages"] for row in rows.values()], [["en"], [], None, None]
        )
        file_stream.__aexit__.assert_awaited_once()
        for stream, request in zip(
            [False, True],
            client.audio.transcriptions.create.await_args_list,
            strict=True,
        ):
            self.assertEqual(
                request.kwargs["file"], ("reservation.wav", wav, "audio/wav")
            )
            self.assertEqual(request.kwargs["model"], "gpt-transcribe")
            self.assertEqual(request.kwargs["stream"], stream)
            self.assertEqual(request.kwargs["response_format"], "json")
            self.assertEqual(request.kwargs["languages"], ["en"])
            self.assertNotIn("language", request.kwargs)

        for connection, request, model in zip(
            [live, committed],
            client.realtime.connect.call_args_list,
            ["gpt-live-transcribe", "gpt-transcribe"],
            strict=True,
        ):
            self.assertEqual(
                request.kwargs, {"extra_query": {"intent": "transcription"}}
            )
            session = connection.session.update.await_args.kwargs["session"]
            self.assertEqual(session["type"], "transcription")
            config = session["audio"]["input"]
            self.assertEqual(config["format"], {"type": "audio/pcm", "rate": 24000})
            self.assertIsNone(config["turn_detection"])
            self.assertEqual(config["transcription"]["model"], model)
            self.assertEqual(config["transcription"]["languages"], ["en"])
            self.assertNotIn("language", config["transcription"])
            if connection is live:
                self.assertEqual(config["transcription"]["delay"], "low")
            else:
                self.assertNotIn("delay", config["transcription"])
            buffer = connection.input_audio_buffer
            chunks = [
                base64.b64decode(call.kwargs["audio"], validate=True)
                for call in buffer.append.await_args_list
            ]
            self.assertTrue(all(0 < len(chunk) <= 4800 for chunk in chunks))
            self.assertEqual(b"".join(chunks), pcm)
            buffer.commit.assert_awaited_once_with()
            self.assertEqual(buffer.method_calls[-1][0], "commit")
            connection.__aexit__.assert_awaited_once()
        self.assertAlmostEqual(
            sum(call.args[0] for call in pause.await_args_list), len(pcm) / 48000
        )

    async def test_file_requires_done_event(self):
        for last in [event("transcript.text.delta", delta="partial"), event("error")]:
            stream = stream_of(last)
            client = MagicMock()
            client.audio.transcriptions.create = AsyncMock(return_value=stream)
            with self.assertRaises(RuntimeError):
                await demo.transcribe_file(client, b"wav", stream=True)
            stream.__aexit__.assert_awaited_once()

    async def test_unrelated_items_cannot_supply_a_result(self):
        connection = AsyncMock()
        connection.recv.side_effect = [
            event(TRANSCRIPT + "delta", item_id="other"),
            event(TRANSCRIPT + "delta", item_id="turn"),
            event("input_audio_buffer.committed", item_id="turn"),
            event(TRANSCRIPT + "completed", item_id="other", transcript="wrong"),
            event(TRANSCRIPT + "delta", item_id="turn"),
            event(
                TRANSCRIPT + "completed",
                item_id="turn",
                transcript="right",
                languages=[Record(code="en")],
            ),
        ]
        self.assertEqual(
            await demo.receive_turn(connection),
            {"text": "right", "languages": ["en"], "deltas": 2},
        )

    async def test_realtime_errors_stop_the_turn(self):
        for kind in ("error", TRANSCRIPT + "failed"):
            connection = AsyncMock()
            connection.recv.return_value = event(kind)
            with self.assertRaises(RuntimeError):
                await demo.receive_turn(connection)

    async def test_wrong_session_model_stops_before_sending_audio(self):
        client = MagicMock()
        connection = connection_for("other", "a")
        client.realtime.connect.return_value = connection
        with self.assertRaisesRegex(RuntimeError, "Unexpected transcription model"):
            await demo.transcribe_turn(client, b"pcm", model=demo.LIVE_MODEL)
        connection.input_audio_buffer.append.assert_not_awaited()
        connection.__aexit__.assert_awaited_once()

    async def test_missing_completion_is_bounded(self):
        client = MagicMock()
        client.__aenter__.return_value = client

        async def stall(**kwargs):
            await asyncio.Event().wait()

        client.audio.transcriptions.create = stall
        timeout = asyncio.timeout
        with (
            patch.object(demo, "AsyncOpenAI", return_value=client),
            patch("asyncio.timeout", return_value=timeout(0)),
            self.assertRaises(TimeoutError),
        ):
            await demo.run(b"wav", b"pcm")
        client.__aexit__.assert_awaited_once()

    async def test_committed_turn_timeout_cancels_receive_before_closing(self):
        client, _, live, committed = comparison_client()
        receive = committed.recv
        deadline = asyncio.timeout(None)
        cleanup = []

        async def withhold_completion():
            message = await receive()
            if message.type != TRANSCRIPT + "completed":
                return message
            # Expire the real deadline only after the commit was acknowledged.
            deadline.reschedule(asyncio.get_running_loop().time())
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cleanup.append("cancelled")
                raise

        committed.recv = withhold_completion
        committed.__aexit__.side_effect = lambda *_: cleanup.append("connection")
        client.__aexit__.side_effect = lambda *_: cleanup.append("client")
        with (
            patch.object(demo, "AsyncOpenAI", return_value=client),
            patch("asyncio.sleep", new_callable=AsyncMock),
            patch("asyncio.timeout", return_value=deadline) as timeout,
            self.assertRaises(TimeoutError),
        ):
            await asyncio.wait_for(demo.run(b"wav", b"pcm"), timeout=5)

        timeout.assert_called_once_with(90)
        self.assertTrue(deadline.expired())
        live.__aexit__.assert_awaited_once()
        committed.input_audio_buffer.commit.assert_awaited_once_with()
        self.assertEqual(cleanup, ["cancelled", "connection", "client"])

    def test_empty_transcript_is_not_a_success_for_this_clip(self):
        with self.assertRaises(ValueError):
            demo.result("   ", Record(languages=[]))


if __name__ == "__main__":
    unittest.main()
