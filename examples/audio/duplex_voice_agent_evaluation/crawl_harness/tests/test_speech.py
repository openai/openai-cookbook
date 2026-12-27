"""Exercise caller synthesis with the SDK and an in-memory Speech endpoint."""

from __future__ import annotations

import asyncio
import json
from argparse import Namespace
from collections.abc import Awaitable, Callable
from pathlib import Path
from unittest.mock import AsyncMock

import httpx2
import pytest
from openai import APIStatusError, AsyncOpenAI

from assistants.errors import LiveResponseError
from crawl_harness import evaluate
from crawl_harness.audio_cache import CallerAudioCache

PCM = b"\x01\x00" * 480


def _client(handler: Callable[[httpx2.Request], Awaitable[httpx2.Response]]) -> AsyncOpenAI:
    return AsyncOpenAI(
        api_key="test-key",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler), trust_env=False),
    )


def _error(status: int, code: str | None) -> httpx2.Response:
    return httpx2.Response(status, json={"error": {"code": code, "message": "Speech error"}})


@pytest.fixture
def batch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Namespace:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    # Stop at the assistant boundary so even successful cache reads need no live session.
    session = AsyncMock(side_effect=LiveResponseError("test session", failure_stage="session"))
    monkeypatch.setattr(evaluate, "_run_session", session)
    return evaluate.parse_args(
        [
            "--max-examples",
            "4",
            "--concurrency",
            "4",
            "--results-dir",
            str(tmp_path / "results"),
            "--audio-cache-dir",
            str(tmp_path / "cache"),
        ]
    )


@pytest.mark.parametrize("status,model", [(403, "gpt-4o-mini-tts"), (404, "other-model")])
async def test_denial_skips_only_cache_misses_in_this_run(
    batch: Namespace, monkeypatch: pytest.MonkeyPatch, status: int, model: str
) -> None:
    batch.tts_model = model
    cached = evaluate.load_dataset(batch.data)[3]
    CallerAudioCache(batch.audio_cache_dir).load_or_create(
        cached.id,
        text=cached.input.text,
        model=model,
        voice=batch.voice,
        sample_rate_hz=batch.sample_rate_hz,
        synthesize=lambda: PCM,
    )
    sent = []
    denied = True

    async def respond(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return _error(status, "model_not_found") if denied else httpx2.Response(200, content=PCM)

    monkeypatch.setattr(evaluate, "AsyncOpenAI", lambda: _client(respond))
    path = await evaluate.run_evals(batch)
    report = json.loads((path / "results.json").read_text())
    assert len(sent) == 1
    assert sent[0]["model"] == model
    errors = [row["error"] for row in report["results"]]
    assert errors[-1]["stage"] == "session"
    assert all(error["stage"] == "audio_synthesis" for error in errors[:-1])
    messages = [error["message"] for error in errors[:-1]]
    assert sum("No Speech request sent" in message for message in messages) == 2
    assert all(f"HTTP {status} (model_not_found)" in message for message in messages)
    assert all(("Realtime API" in message) == (model == "gpt-4o-mini-tts") for message in messages)
    assert all(("January 6, 2027" in message) == (model == "gpt-4o-mini-tts") for message in messages)

    denied = False
    sent.clear()
    await evaluate.run_evals(batch)
    assert len(sent) == 3
    assert len(list(batch.audio_cache_dir.glob("*.wav"))) == 4


async def test_cancelling_the_batch_does_not_start_waiting_requests(
    batch: Namespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    all_entered = asyncio.Event()
    started = asyncio.Event()
    finished = asyncio.Event()
    sent = []
    entered = 0
    synthesize = evaluate._CallerSpeech.synthesize

    async def track(self: evaluate._CallerSpeech, text: str) -> bytes:
        nonlocal entered
        entered += 1
        if entered == batch.max_examples:
            all_entered.set()
        return await synthesize(self, text)

    async def hold(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        started.set()
        try:
            return await asyncio.Future[httpx2.Response]()
        finally:
            finished.set()

    monkeypatch.setattr(evaluate._CallerSpeech, "synthesize", track)
    monkeypatch.setattr(evaluate, "AsyncOpenAI", lambda: _client(hold))
    run = asyncio.create_task(evaluate.run_evals(batch))
    try:
        async with asyncio.timeout(5):
            await started.wait()
            await all_entered.wait()
    finally:
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run
    assert finished.is_set()
    assert len(sent) == 1
    assert not batch.audio_cache_dir.exists()


@pytest.mark.parametrize("status,code", [(503, None), (404, None), (403, "other"), (400, "model_not_found")])
async def test_other_errors_release_parallel_requests(status: int, code: str | None) -> None:
    parallel = asyncio.Barrier(2)

    async def fail(request: httpx2.Request) -> httpx2.Response:
        if json.loads(request.content)["input"] != "first":
            await parallel.wait()
        return _error(status, code)

    async with _client(fail) as client, asyncio.timeout(5):
        speech = evaluate._CallerSpeech(client, "model", "marin")
        with pytest.raises(APIStatusError):
            await speech.synthesize("first")
        results = await asyncio.gather(speech.synthesize("second"), speech.synthesize("third"), return_exceptions=True)
        assert all(isinstance(result, APIStatusError) for result in results)


async def test_late_denial_preserves_in_flight_audio_and_stops_new_requests() -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    sent = []

    async def respond(request: httpx2.Request) -> httpx2.Response:
        text = json.loads(request.content)["input"]
        sent.append(text)
        if text == "in flight":
            started.set()
            await release.wait()
        if text == "denied":
            return _error(404, "model_not_found")
        return httpx2.Response(200, content=PCM)

    async with _client(respond) as client, asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        speech = evaluate._CallerSpeech(client, "model", "marin")
        assert await speech.synthesize("first") == PCM
        recording = tasks.create_task(speech.synthesize("in flight"))
        await started.wait()
        with pytest.raises(LiveResponseError, match="model_not_found"):
            await speech.synthesize("denied")
        release.set()
        assert await recording == PCM
        with pytest.raises(LiveResponseError, match="No Speech request sent"):
            await speech.synthesize("skipped")
    assert sent == ["first", "in flight", "denied"]
