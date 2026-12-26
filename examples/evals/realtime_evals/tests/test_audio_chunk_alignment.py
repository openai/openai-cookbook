import asyncio
import base64
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared.realtime_harness_utils import (
    compute_bytes_per_chunk,
    stream_audio_to_connection,
)


def test_pcm16_chunk_size_stays_sample_aligned() -> None:
    bytes_per_chunk = compute_bytes_per_chunk(
        sample_rate_hz=44_100,
        chunk_ms=15,
        bytes_per_sample=2,
    )

    assert bytes_per_chunk == 1_322
    assert bytes_per_chunk % 2 == 0


def test_single_byte_formats_keep_expected_chunk_size() -> None:
    assert compute_bytes_per_chunk(8_000, 15, 1) == 120


def test_integer_sample_count_is_not_truncated_by_float_rounding() -> None:
    # 24_000 * 9 / 1_000 is exactly 216 samples.
    assert compute_bytes_per_chunk(24_000, 9, 2) == 432
    # Fractional sample counts still use complete samples only.
    assert compute_bytes_per_chunk(44_100, 15, 2) == 1_322


@pytest.mark.parametrize(
    ("duration", "expected_bytes"),
    [
        (0.009, 432),  # 216 samples, despite floating-point rounding.
        (0.00901, 434),  # A fractional sample requires one more whole sample.
    ],
)
def test_minimum_duration_pads_to_whole_pcm16_samples(
    duration: float, expected_bytes: int
) -> None:
    connection = AsyncMock()
    audio = b"\x01\x02"
    asyncio.run(
        stream_audio_to_connection(
            connection,
            audio,
            chunk_ms=9,
            sample_rate_hz=24_000,
            input_audio_format="pcm16",
            real_time=False,
            minimum_duration_seconds=duration,
        )
    )

    chunks = [
        base64.b64decode(call.kwargs["audio"])
        for call in connection.input_audio_buffer.append.await_args_list
    ]
    assert all(len(chunk) % 2 == 0 for chunk in chunks)
    assert b"".join(chunks) == audio.ljust(expected_bytes, b"\x00")
