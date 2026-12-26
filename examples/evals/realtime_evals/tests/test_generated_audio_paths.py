"""Offline path roundtrips for configurable walk-harness output locations."""

import argparse
import asyncio
import os
import struct
import sys
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import AsyncMock

import pandas as pd
import pytest

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from walk_harness import generate_audio
from walk_harness.run_realtime_evals import resolve_audio_path


@pytest.mark.parametrize("layout", ["nested", "sibling", "parent", "same_directory"])
@pytest.mark.parametrize(
    "path_mode",
    [
        "relative",
        "absolute",
        "mixed",
        "csv_absolute",
        "csv_symlinked",
        "audio_symlinked",
    ],
)
@pytest.mark.parametrize("existing", [False, True])
def test_generated_manifest_resolves_to_requested_audio(
    tmp_path, monkeypatch, layout, path_mode, existing
):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "source.csv"
    pd.DataFrame(
        [
            {
                "example_id": "synthetic",
                "user_text": "Synthetic request.",
                "gt_tool_call": "lookup",
                "gt_tool_call_arg": "{}",
                "expected_keywords": "unused",
            }
        ]
    ).to_csv(source, index=False)
    layouts = {
        "nested": ("results/audio", "results/manifest.csv"),
        "sibling": ("audio", "results/manifest.csv"),
        "parent": ("audio", "audio/manifests/manifest.csv"),
        "same_directory": ("results", "results/manifest.csv"),
    }
    audio_name, csv_name = layouts[layout]
    audio_dir, output_csv = Path(audio_name), Path(csv_name)
    if path_mode in ("absolute", "mixed"):
        audio_dir = tmp_path / audio_dir
    if path_mode in ("absolute", "csv_absolute"):
        output_csv = tmp_path / output_csv
    if path_mode in ("csv_symlinked", "audio_symlinked"):
        linked_root = tmp_path / "linked_root"
        try:
            linked_root.symlink_to(tmp_path, target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip("directory symlinks are unavailable")
        if path_mode == "csv_symlinked":
            output_csv = linked_root / output_csv
        else:
            audio_dir = linked_root / audio_dir
    target = (audio_dir / "synthetic.wav").resolve()
    if existing:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"Old recording")

    samples = b"\xff\xff"
    fmt = struct.pack("<HHIIHH", 7, 1, 8000, 8000, 1, 8)
    chunks = b"fmt " + struct.pack("<I", len(fmt)) + fmt
    chunks += b"data" + struct.pack("<I", len(samples)) + samples
    wav = b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"WAVE" + chunks

    def encode(pcm, output_path, input_sample_rate_hz, target_sample_rate_hz):
        assert pcm == b"abcd"
        output_path.write_bytes(wav)

    args = argparse.Namespace(
        source_csv=source,
        output_dir=audio_dir,
        output_csv=output_csv,
        tts_model="synthetic-model",
        voice="synthetic-voice",
        tts_sample_rate_hz=24000,
        target_sample_rate_hz=8000,
        overwrite=False,
    )
    synthesize = AsyncMock(return_value=b"abcd")
    monkeypatch.setattr(generate_audio.shutil, "which", lambda _: "/usr/bin/ffmpeg")
    monkeypatch.setattr(generate_audio, "AsyncOpenAI", lambda: nullcontext(object()))
    monkeypatch.setattr(generate_audio, "synthesize_caller", synthesize)
    monkeypatch.setattr(generate_audio, "encode_pcm_to_ulaw_wav", encode)
    if existing:
        with pytest.raises(FileExistsError):
            asyncio.run(generate_audio.generate(args))
        synthesize.assert_not_awaited()
        assert target.read_bytes() == b"Old recording"
        assert not output_csv.exists()
        args.overwrite = True
    asyncio.run(generate_audio.generate(args))
    synthesize.assert_awaited_once()

    manifest = pd.read_csv(output_csv)
    relative = manifest.loc[0, "audio_path"]
    assert not Path(relative).is_absolute()
    assert (
        relative
        == Path(os.path.relpath(target, output_csv.parent.resolve())).as_posix()
    )
    replay = resolve_audio_path(relative, output_csv)
    assert replay.resolve() == target
    assert generate_audio.read_ulaw_wav(replay, 8000) == samples
    assert manifest.loc[0, "example_id"] == "synthetic"
    assert manifest.loc[0, "user_text"] == "Synthetic request."
    assert "expected_keywords" not in manifest.columns
