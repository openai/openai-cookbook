"""Imported datasets cannot redirect or alias writable artifacts."""

from __future__ import annotations

import base64
import importlib
import json
import os
from copy import deepcopy
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from crawl_harness.audio_cache import CallerAudioCache
from shared import private_files
from shared.artifacts import artifact_path, create_run_directory, scenario_audio_directory, validate_artifact_id
from shared.audio.pcm import read_mono_wav, write_mono_wav
from shared.scenarios import ScenarioDataset, load_scenario_dataset
from walk_harness.generate_audio import generate, parse_args

ROOT = Path(__file__).resolve().parents[2]
BAD_IDS = [
    "/tmp/escape",
    "../escape",
    "a/b",
    "a\\b",
    "C:escape",
    "\\\\server\\share",
    ".",
    "..",
    "bad\nname",
    "bad\x00name",
    "name.",
    "name ",
    "CON",
    "nul.txt",
    "LPT9",
    "x" * 101,
]


def _scenario(identifier: str, recording: str | None = None) -> dict:
    item = {
        "id": identifier,
        "title": "Sample",
        "interaction": "single_turn",
        "input": {"text": "Hello"},
        "expected": {"answer": "Hello"},
    }
    if recording is not None:
        item["input"]["recordings"] = [{"id": "recording", "path": recording}]
    return item


def _dataset(path: Path, scenarios: list[dict]) -> Path:
    path.write_text(json.dumps({"schema_version": "1.0", "scenarios": scenarios}))
    return path


def _client() -> MagicMock:
    client = MagicMock()
    connection = client.realtime.connect.return_value.__aenter__.return_value
    connection.response.create = AsyncMock()
    connection.__aiter__.return_value = [
        SimpleNamespace(type="response.output_audio.delta", delta=base64.b64encode(b"\x01\x00" * 480)),
        SimpleNamespace(type="response.done", response=SimpleNamespace(status="completed", audio=None)),
    ]
    return client


@pytest.mark.parametrize("identifier", BAD_IDS)
def test_reject_unsafe_portable_identifiers(identifier: str) -> None:
    with pytest.raises(ValueError, match="artifact id"):
        ScenarioDataset.model_validate({"scenarios": [_scenario(identifier)]})


def test_safe_ids_are_not_silently_normalized() -> None:
    for identifier in ("a", "A.b_c-9", "x" * 100):
        assert validate_artifact_id(identifier) == identifier
    with pytest.raises(ValueError, match="case-insensitive"):
        ScenarioDataset.model_validate({"scenarios": [_scenario("Sample"), _scenario("sample")]})


@pytest.mark.parametrize("module", ["crawl_harness", "walk_harness", "run_harness"])
@pytest.mark.parametrize("invalid", ["absolute", "../escape", "a\\b", "x" * 101, "case_collision"])
@pytest.mark.asyncio
async def test_entire_import_is_rejected_before_run_creation(
    tmp_path: Path,
    module: str,
    invalid: str,
) -> None:
    evaluator = importlib.import_module(f"{module}.evaluate")
    first = load_scenario_dataset(ROOT / module / "data/scenarios.json").scenarios[0].model_dump(mode="json")
    second = deepcopy(first)
    escaped = tmp_path / "escaped"
    second["id"] = (
        str(escaped) if invalid == "absolute" else first["id"].upper() if invalid == "case_collision" else invalid
    )
    data = _dataset(tmp_path / "data.json", [first, second])
    results = tmp_path / "results"
    args = evaluator.parse_args(
        [
            "--data",
            str(data),
            "--results-dir",
            str(results),
            "--offline",
            "--example",
            first["id"],
            "--max-examples",
            "1",
        ]
    )
    with pytest.raises(ValueError):
        await evaluator.run_evals(args)
    assert not results.exists()
    assert not escaped.exists()
    assert not escaped.with_suffix(".jsonl").exists()


@pytest.mark.parametrize("kind", ["directory", "file", "internal", "dangling", "hardlink"])
def test_destinations_reject_existing_links(tmp_path: Path, kind: str) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "victim.wav"
    victim.write_bytes(b"untouched")
    if kind == "directory":
        (root / "sample").symlink_to(outside, target_is_directory=True)
    else:
        (root / "sample").mkdir()
        target = root / "sample/input.wav"
        if kind == "hardlink":
            target.hardlink_to(victim)
        elif kind == "internal":
            inside = root / "other.wav"
            inside.write_bytes(b"untouched")
            target.symlink_to(inside)
        else:
            target.symlink_to(victim if kind == "file" else outside / "missing")
    with pytest.raises(ValueError, match="link"):
        scenario_audio_directory(root, "sample")
    assert victim.read_bytes() == b"untouched"


@pytest.mark.parametrize(
    "part",
    [
        "../escape",
        "/tmp/escape",
        r"C:\escape",
        r"a\b",
        PurePosixPath(r"a\b"),
        PureWindowsPath(r"C:escape"),
        PureWindowsPath(r"C:\escape"),
        PureWindowsPath(r"\\server\share\escape"),
        PureWindowsPath(r"audio\..\escape"),
    ],
)
def test_destination_rejects_nonrelative_paths(tmp_path: Path, part: str | PurePath) -> None:
    with pytest.raises(ValueError):
        artifact_path(tmp_path, part)


def test_rooted_path_cannot_reset_an_earlier_directory(tmp_path: Path) -> None:
    # On Windows this keeps the drive and lands inside the root, but outside audio/.
    rooted = PureWindowsPath("/", *tmp_path.resolve().parts[1:], "sample.wav")
    with pytest.raises(ValueError, match="must be relative"):
        artifact_path(tmp_path, "audio", rooted)


@pytest.mark.parametrize("part", [PurePosixPath("audio", "sample.wav"), PureWindowsPath("audio", "sample.wav")])
def test_destination_accepts_relative_path_objects_on_any_platform(tmp_path: Path, part: PurePath) -> None:
    assert artifact_path(tmp_path, part) == tmp_path.resolve() / "audio" / "sample.wav"


def test_destination_preserves_mixed_relative_parts(tmp_path: Path) -> None:
    subdir = PureWindowsPath("conditioned", "clean")
    assert artifact_path(tmp_path, "audio", subdir, Path("COM10.wav")) == (
        tmp_path.resolve() / "audio/conditioned/clean/COM10.wav"
    )


def test_run_directory_is_never_reused(tmp_path: Path) -> None:
    run = create_run_directory(tmp_path, "run_test")
    marker = run / "results.json"
    marker.write_text("untouched")
    with pytest.raises(FileExistsError):
        create_run_directory(tmp_path, "run_test")
    assert marker.read_text() == "untouched"


@pytest.mark.parametrize("module", ["crawl_harness", "walk_harness", "run_harness"])
@pytest.mark.asyncio
async def test_harness_refuses_preexisting_run_symlink(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    module: str,
) -> None:
    evaluator = importlib.import_module(f"{module}.evaluate")
    results = tmp_path / "results"
    results.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (results / "fixed_run").symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(evaluator, "build_timestamped_run_name", lambda **_: "fixed_run")
    args = evaluator.parse_args(["--offline", "--max-examples", "1", "--results-dir", str(results)])
    with pytest.raises(ValueError, match="symlink"):
        await evaluator.run_evals(args)
    assert list(outside.iterdir()) == []


def test_cache_checks_destination_before_synthesis(tmp_path: Path) -> None:
    cache = CallerAudioCache(tmp_path / "cache", refresh=True)
    params = dict(text="hi", model="model", voice="voice", sample_rate_hz=24000)
    target = cache.path_for("sample", **params)
    target.parent.mkdir()
    victim = tmp_path / "victim"
    victim.write_bytes(b"untouched")
    target.symlink_to(victim)
    with pytest.raises(ValueError, match="symlink"):
        cache.load_or_create("sample", **params, synthesize=lambda: pytest.fail("TTS must not run"))
    assert victim.read_bytes() == b"untouched"


@pytest.mark.parametrize(
    "bad_path",
    [
        "../victim.wav",
        "/tmp/victim.wav",
        "audio/../victim.wav",
        "audio/NUL.wav",
        "audio/nul .wav",
        "audio/LpT1  .wav",
        "audio/CONIN$.wav",
        "audio/conout$/victim.wav",
        "audio/dir./victim.wav",
        "audio/victim:stream.wav",
    ],
)
@pytest.mark.asyncio
async def test_generator_preflights_every_recording(tmp_path: Path, bad_path: str) -> None:
    source = _dataset(tmp_path / "data.json", [_scenario("first", "audio/first.wav"), _scenario("second", bad_path)])
    client = _client()
    with pytest.raises(ValueError):
        await generate(parse_args(["--data", str(source), "--force"]), client=client)
    client.realtime.connect.assert_not_called()
    assert not (tmp_path / "audio").exists()


async def test_generator_interprets_backslashes_using_the_native_filesystem(tmp_path: Path) -> None:
    source = _dataset(tmp_path / "data.json", [_scenario("sample", r"audio\sample.wav")])
    client = _client()
    args = parse_args(["--data", str(source)])
    if os.name == "nt":
        assert await generate(args, client) == 1
        assert (tmp_path / "audio/sample.wav").is_file()
    else:
        with pytest.raises(ValueError):
            await generate(args, client)
        client.realtime.connect.assert_not_called()


async def test_generator_writes_wav_and_dataset_without_windows_fchmod(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Model Python 3.12 on Windows without changing the OS seen by pathlib.
    windows_os = SimpleNamespace(**vars(os))
    windows_os.name = "nt"
    monkeypatch.delattr(windows_os, "fchmod", raising=False)
    monkeypatch.setattr(private_files, "os", windows_os)
    source = _dataset(tmp_path / "data.json", [_scenario("sample")])
    output = tmp_path / "derived/scenarios.json"
    args = parse_args(["--data", str(source), "--output-data", str(output)])
    client = _client()

    assert await generate(args, client) == 1
    recording = load_scenario_dataset(output).scenarios[0].input.recordings[0]
    assert read_mono_wav(output.parent / recording.path, sample_rate_hz=24_000) == b"\x01\x00" * 480
    assert await generate(args, client) == 0
    client.realtime.connect.assert_called_once()


@pytest.mark.parametrize("force", [False, True])
async def test_generator_can_retry_after_a_truncated_later_source(tmp_path: Path, force: bool) -> None:
    source = _dataset(tmp_path / "data.json", [_scenario("first", "a.wav"), _scenario("second", "b.wav")])
    write_mono_wav(tmp_path / "a.wav", b"\x01\x00" * 480, 24_000)
    second = write_mono_wav(tmp_path / "b.wav", b"\x02\x00" * 480, 24_000)
    output = tmp_path / "derived/scenarios.json"
    flags = ["--data", str(source), "--output-data", str(output), "--condition", "noisy"]
    client = _client()
    if force:
        assert await generate(parse_args([*flags, "--seed", "41"]), client) == 2
        flags.append("--force")

    def snapshot() -> dict[Path, bytes]:
        return {p: p.read_bytes() for p in output.parent.rglob("*") if p.is_file()}

    before = snapshot()
    intact = second.read_bytes()
    second.write_bytes(intact[:-2])
    with pytest.raises(ValueError, match="truncated"):
        await generate(parse_args([*flags, "--seed", "42"]), client)
    assert snapshot() == before

    second.write_bytes(intact)
    assert await generate(parse_args([*flags, "--seed", "42"]), client) == 2
    assert len(list(output.parent.rglob("*.wav"))) == 2
    assert output.is_file()
    client.realtime.connect.assert_not_called()


@pytest.mark.parametrize("background", [False, True])
async def test_generator_validates_recordings_before_paid_synthesis(tmp_path: Path, background: bool) -> None:
    damaged = write_mono_wav(tmp_path / "b.wav", bytes(200), 24_000)
    damaged.write_bytes(damaged.read_bytes()[:-2])
    scenarios = [_scenario("tts")]
    if not background:
        scenarios.append(_scenario("recorded", "b.wav"))
    source = _dataset(tmp_path / "data.json", scenarios)
    output = tmp_path / "derived/scenarios.json"
    flags = ["--data", str(source), "--output-data", str(output)]
    if background:
        flags.extend(["--background-speech", str(damaged)])
    client = _client()
    with pytest.raises(ValueError, match="truncated"):
        await generate(parse_args(flags), client)
    client.realtime.connect.assert_not_called()
    assert not list(output.parent.rglob("*.wav"))


async def test_generator_validates_existing_output_and_force_can_repair_it(tmp_path: Path) -> None:
    source = _dataset(tmp_path / "data.json", [_scenario("sample", "caller.wav")])
    write_mono_wav(tmp_path / "caller.wav", bytes(200), 24_000)
    output = tmp_path / "derived/scenarios.json"
    flags = ["--data", str(source), "--output-data", str(output)]
    client = _client()
    assert await generate(parse_args(flags), client) == 1
    recording = output.parent / "audio/sample_clean.wav"
    intact = recording.read_bytes()
    recording.write_bytes(intact[:-2])
    with pytest.raises(ValueError, match="truncated"):
        await generate(parse_args(flags), client)
    assert await generate(parse_args([*flags, "--force"]), client) == 1
    assert recording.read_bytes() == intact
    client.realtime.connect.assert_not_called()


async def test_generator_discards_pending_files_on_synthesis_failure(tmp_path: Path) -> None:
    source = _dataset(tmp_path / "data.json", [_scenario("first"), _scenario("second")])
    output = tmp_path / "derived/scenarios.json"
    client = _client()
    client.realtime.connect.side_effect = [client.realtime.connect.return_value, RuntimeError("TTS failed")]
    with pytest.raises(RuntimeError, match="TTS failed"):
        await generate(parse_args(["--data", str(source), "--output-data", str(output)]), client)
    assert not output.exists()
    assert not list(output.parent.rglob("*.wav"))


@pytest.mark.parametrize("kind", ["directory", "file", "internal", "hardlink"])
@pytest.mark.asyncio
async def test_generator_refuses_linked_destinations(tmp_path: Path, kind: str) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "victim.wav"
    victim.write_bytes(b"untouched")
    audio = tmp_path / "audio"
    if kind == "directory":
        audio.symlink_to(outside, target_is_directory=True)
    else:
        audio.mkdir()
        target = audio / "sample.wav"
        if kind == "hardlink":
            target.hardlink_to(victim)
        elif kind == "internal":
            other = audio / "other.wav"
            other.write_bytes(b"untouched")
            target.symlink_to(other)
        else:
            target.symlink_to(victim)
    data = _dataset(tmp_path / "data.json", [_scenario("sample", "audio/sample.wav")])
    client = _client()
    with pytest.raises(ValueError, match="link"):
        await generate(parse_args(["--data", str(data), "--force"]), client=client)
    client.realtime.connect.assert_not_called()
    assert victim.read_bytes() == b"untouched"


@pytest.mark.parametrize("second_path", ["audio/shared.wav", "audio/SHARED.wav"])
@pytest.mark.asyncio
async def test_force_cannot_overwrite_an_unselected_scenarios_recording(tmp_path: Path, second_path: str) -> None:
    data = _dataset(tmp_path / "data.json", [_scenario("first", "audio/shared.wav"), _scenario("second", second_path)])
    client = _client()
    with pytest.raises(ValueError, match="collision"):
        await generate(parse_args(["--data", str(data), "--example", "first", "--force"]), client=client)
    client.realtime.connect.assert_not_called()
    assert not (tmp_path / "audio").exists()


@pytest.mark.asyncio
async def test_derived_names_cannot_collide_with_existing_scenario_owners(tmp_path: Path) -> None:
    source = _dataset(tmp_path / "source.json", [_scenario("first")])
    output = _dataset(tmp_path / "output.json", [_scenario("other", "audio/first_clean.wav")])
    client = _client()
    with pytest.raises(ValueError, match="collision"):
        await generate(parse_args(["--data", str(source), "--output-data", str(output), "--force"]), client=client)
    client.realtime.connect.assert_not_called()


@pytest.mark.asyncio
async def test_derived_ids_are_validated_before_tts(tmp_path: Path) -> None:
    source = _dataset(tmp_path / "source.json", [_scenario("x" * 100)])
    client = _client()
    with pytest.raises(ValueError, match="artifact id"):
        await generate(parse_args(["--data", str(source), "--vary-conditions"]), client=client)
    client.realtime.connect.assert_not_called()


@pytest.mark.asyncio
async def test_external_wav_can_be_read_but_not_overwritten(tmp_path: Path) -> None:
    external = tmp_path / "external.wav"
    write_mono_wav(external, b"\x01\x00" * 480, 24000)
    original = external.read_bytes()
    data = _dataset(tmp_path / "source.json", [_scenario("sample", str(external))])
    client = _client()
    with pytest.raises(ValueError):
        await generate(parse_args(["--data", str(data), "--force"]), client=client)
    output = tmp_path / "derived/data.json"
    assert await generate(parse_args(["--data", str(data), "--output-data", str(output)]), client=client) == 1
    client.realtime.connect.assert_not_called()
    assert external.read_bytes() == original
    assert (output.parent / "audio/sample_clean.wav").is_file()
