import asyncio
import base64
import sys
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared.realtime_harness_utils import (
    MAX_TOOL_FOLLOWUPS,
    RealtimeResponseError,
    collect_realtime_response,
    synthesize_caller,
)


class FakeEvent:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def model_dump(self) -> dict:
        return self._payload


class FakeResponseResource:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def create(self, response=None) -> None:
        self.calls.append({"response": response})


class FakeConversationItemResource:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def create(self, item: dict) -> None:
        self.calls.append(item)


class FakeConversationResource:
    def __init__(self) -> None:
        self.item = FakeConversationItemResource()


class FakeConnection:
    def __init__(self, payloads: list[dict], *, stall_seconds: float = 0.0) -> None:
        self._payloads = [FakeEvent(payload) for payload in payloads]
        self._stall_seconds = stall_seconds
        self.response = FakeResponseResource()
        self.conversation = FakeConversationResource()

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self._payloads:
            return self._payloads.pop(0)
        if self._stall_seconds > 0:
            await asyncio.sleep(self._stall_seconds)
        raise StopAsyncIteration


def test_collect_realtime_response_times_out() -> None:
    async def run_test() -> None:
        connection = FakeConnection([], stall_seconds=1.0)

        try:
            await collect_realtime_response(
                connection,
                {},
                response_timeout_seconds=0.01,
            )
        except RealtimeResponseError as exc:
            assert exc.failure_stage == "response_timeout"
        else:
            raise AssertionError("Expected realtime timeout to raise")

    asyncio.run(run_test())


def test_collect_realtime_response_raises_on_error_event() -> None:
    async def run_test() -> None:
        connection = FakeConnection(
            [
                {
                    "type": "error",
                    "error": {
                        "type": "server_error",
                        "code": "bad_request",
                        "message": "Something went wrong",
                    },
                }
            ]
        )

        try:
            await collect_realtime_response(connection, {})
        except RealtimeResponseError as exc:
            assert exc.failure_stage == "response_error"
            assert exc.error_code == "bad_request"
        else:
            raise AssertionError("Expected realtime error event to raise")

    asyncio.run(run_test())


def test_collect_realtime_response_requires_completed_status() -> None:
    async def run_test() -> None:
        connection = FakeConnection(
            [
                {
                    "type": "response.done",
                    "response": {
                        "status": "incomplete",
                        "status_details": {"reason": "max_output_tokens"},
                        "output": [],
                        "usage": {},
                    },
                }
            ]
        )

        try:
            await collect_realtime_response(connection, {})
        except RealtimeResponseError as exc:
            assert exc.failure_stage == "response_status"
            assert exc.response_status == "incomplete"
        else:
            raise AssertionError("Expected non-completed response to raise")

    asyncio.run(run_test())


def test_collect_realtime_response_returns_completed_response() -> None:
    async def run_test() -> None:
        connection = FakeConnection(
            [
                {"type": "response.output_text.delta", "delta": "Hello"},
                {
                    "type": "response.done",
                    "response": {
                        "status": "completed",
                        "output": [],
                        "usage": {
                            "output_tokens": 4,
                            "output_token_details": {
                                "audio_tokens": 0,
                                "text_tokens": 4,
                            },
                        },
                    },
                },
            ]
        )

        result = await collect_realtime_response(connection, {})

        assert result["assistant_text"] == "Hello"
        assert result["usage"]["output_tokens"] == 4

    asyncio.run(run_test())


def test_caller_sends_a_scripted_line_and_joins_the_audio_events() -> None:
    raw = b"abcd"
    events: list[dict] = [
        {
            "type": "response.output_audio.delta",
            "delta": base64.b64encode(chunk).decode(),
        }
        for chunk in (raw[:2], raw[2:])
    ]
    events.append({"type": "response.done", "response": {"status": "completed"}})
    connection = FakeConnection(events)
    client = MagicMock()
    client.realtime.connect.return_value = nullcontext(connection)
    text = "Where is order A12345?"
    assert asyncio.run(synthesize_caller(client, text, "caller", "marin")) == raw
    client.realtime.connect.assert_called_once_with(model="caller")
    response = connection.response.calls[0]["response"]
    assert response["output_modalities"] == ["audio"]
    assert response["audio"]["output"] == {
        "voice": "marin",
        "format": {"type": "audio/pcm", "rate": 24000},
    }
    assert response["input"][0]["content"] == [{"type": "input_text", "text": text}]
    assert text not in response["instructions"]


@pytest.mark.parametrize("chunk", [b"", b"x"])
def test_caller_rejects_empty_or_incomplete_pcm(chunk: bytes) -> None:
    connection = FakeConnection(
        [
            {
                "type": "response.output_audio.delta",
                "delta": base64.b64encode(chunk).decode(),
            },
            {"type": "response.done", "response": {"status": "completed"}},
        ]
    )
    client = MagicMock()
    client.realtime.connect.return_value = nullcontext(connection)
    with pytest.raises(ValueError, match="PCM16"):
        asyncio.run(synthesize_caller(client, "Hello", "caller", "marin"))


def completed_tool(index: int) -> dict:
    return {
        "type": "response.done",
        "response": {
            "status": "completed",
            "output": [
                {
                    "type": "function_call",
                    "name": "get_order_status",
                    "arguments": "{}",
                    "call_id": f"call_{index}",
                }
            ],
        },
    }


def test_disconnect_after_tool_output_is_incomplete() -> None:
    connection = FakeConnection([completed_tool(0)])
    with pytest.raises(RealtimeResponseError) as failure:
        asyncio.run(collect_realtime_response(connection, {}, tool_mocks={}))
    assert failure.value.failure_stage == "response_missing_done"
    assert len(connection.response.calls) == 2


def test_new_tool_ids_cannot_trigger_unbounded_followups() -> None:
    connection = FakeConnection(
        [completed_tool(i) for i in range(MAX_TOOL_FOLLOWUPS + 1)]
    )
    with pytest.raises(RealtimeResponseError) as failure:
        asyncio.run(collect_realtime_response(connection, {}, tool_mocks={}))
    assert failure.value.failure_stage == "tool_limit"
    assert len(connection.response.calls) == 1 + MAX_TOOL_FOLLOWUPS
