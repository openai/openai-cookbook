"""Offline regression checks for metadata in parallel processor results.

Requires pytest and the example's aiohttp and tiktoken dependencies.
Run: python -m pytest examples/tests/test_parallel_processor_metadata.py -q
"""

import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest


SPEC = importlib.util.spec_from_file_location(
    "parallel_processor_metadata",
    Path(__file__).resolve().parents[1] / "api_request_parallel_processor.py",
)
processor = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = processor
SPEC.loader.exec_module(processor)


@pytest.mark.parametrize("metadata", [None, {}, {"row_id": 1}])
@pytest.mark.parametrize("fails", [False, True])
def test_saved_results_preserve_supplied_metadata(tmp_path, metadata, fails):
    payload = {"error": {"message": "Invalid request"}} if fails else {"data": []}
    request_body = {"model": "text-embedding-3-small", "input": "sample"}
    request = processor.APIRequest(0, request_body, 1, 0, metadata)
    tracker = processor.StatusTracker(num_tasks_started=1, num_tasks_in_progress=1)
    session = MagicMock()
    response = session.post.return_value.__aenter__.return_value
    response.json.return_value = payload
    output = tmp_path / "results.jsonl"
    queue = asyncio.Queue()

    asyncio.run(
        request.call_api(
            session,
            "https://example.invalid/v1/embeddings",
            {},
            queue,
            str(output),
            tracker,
        )
    )

    record = json.loads(output.read_text())
    expected = [request_body, [str(payload)] if fails else payload]
    if metadata is not None:
        expected.append(metadata)
    assert record == expected
    assert tracker.num_tasks_in_progress == 0
    assert tracker.num_tasks_failed == int(fails)
    assert tracker.num_tasks_succeeded == int(not fails)
    assert queue.empty()
