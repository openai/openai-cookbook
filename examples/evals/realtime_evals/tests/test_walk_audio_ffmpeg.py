"""Offline CLI tests for the staged WALK generator. Run from realtime_evals."""

import csv
import shutil
import struct
import sys
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

ROOT_DIR = Path(__file__).resolve().parents[1]
if (ROOT_DIR / "walk_harness").is_dir() and str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from walk_harness import generate_audio
from walk_harness.run_realtime_evals import read_ulaw_wav

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="requires ffmpeg"
)


def test_regenerate_valid_wav_with_real_ffmpeg(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "cases.csv"
    source.write_text(
        "example_id,user_text,gt_tool_call,gt_tool_call_arg\n"
        "one,First request,lookup,{}\n",
        encoding="utf-8",
    )
    output = tmp_path / "audio"
    manifest = tmp_path / "replay.csv"
    wav = output / "one.wav"
    # Two 100 ms PCM16 fixtures at 24 kHz. Reversing polarity changes the payload.
    synthesize = AsyncMock(
        side_effect=[struct.pack("<h", n) * 2400 for n in (4096, -4096)]
    )
    monkeypatch.setattr(generate_audio, "AsyncOpenAI", lambda: nullcontext(object()))
    monkeypatch.setattr(generate_audio, "synthesize_caller", synthesize)
    args = [
        "generate_audio.py",
        "--live",
        "--source-csv",
        str(source),
        "--output-dir",
        str(output),
        "--output-csv",
        str(manifest),
    ]
    monkeypatch.setattr(sys, "argv", args)
    generate_audio.main()
    original = read_ulaw_wav(wav, 8000)
    assert len(original) == 800
    with pytest.raises(FileExistsError):
        generate_audio.main()
    assert synthesize.await_count == 1
    assert read_ulaw_wav(wav, 8000) == original

    source.write_text(
        source.read_text(encoding="utf-8").replace("First", "Second"), encoding="utf-8"
    )
    monkeypatch.setattr(sys, "argv", [*args, "--overwrite"])
    generate_audio.main()
    replacement = read_ulaw_wav(wav, 8000)
    assert len(replacement) == 800
    assert replacement != original
    assert synthesize.await_count == 2
    assert synthesize.await_args.args[1] == "Second request"
    with manifest.open(newline="", encoding="utf-8") as stream:
        (row,) = csv.DictReader(stream)
    assert row["user_text"] == "Second request"
    assert (manifest.parent / row["audio_path"]).samefile(wav)
    assert list(output.iterdir()) == [wav]
