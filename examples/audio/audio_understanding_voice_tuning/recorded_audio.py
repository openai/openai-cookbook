"""Inspect the source recordings used in archived evaluations."""
import hashlib
import json
import wave
from pathlib import Path


def inspect_pcm(stream, expected_sha256: str | None = None) -> dict:
    """Hash a seekable WAV stream and read all declared PCM frames."""
    stream.seek(0)
    digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError("WAV hash differs from the saved run.")
    stream.seek(0)
    streaming_riff = stream.read(8) == b"RIFF\xff\xff\xff\xff"
    stream.seek(0)
    with wave.open(stream, "rb") as wav:
        channels, width, rate, frames, compression, _ = wav.getparams()
        if compression != "NONE" or min(channels, width, rate, frames) <= 0:
            raise ValueError("Expected a nonempty PCM recording.")
        frame_size = channels * width
        # A piped WAV can declare both chunk lengths unknown. Its PCM ends at EOF.
        data_start = stream.tell()
        stream.seek(data_start - 8)
        streaming_data = stream.read(8) == b"data\xff\xff\xff\xff"
        frames_read = 0
        while chunk := wav.readframes(65536):
            count, remainder = divmod(len(chunk), frame_size)
            if remainder:
                raise ValueError("Partial PCM frame.")
            frames_read += count
        if frames_read == 0 or (frames_read != frames and not (streaming_riff and streaming_data)):
            raise ValueError("Truncated PCM data.")
    return {"sha256": digest, "duration_seconds": frames_read / rate, "sample_rate": rate,
            "channels": channels, "frames": frames_read, "sample_width_bytes": width}


def inspect_wav(path: Path, expected_sha256: str | None = None) -> dict:
    with Path(path).open("rb") as stream:
        return inspect_pcm(stream, expected_sha256)


def _verify_score_column(source, group, clips):
    column = group.get("source_column")
    header, *rows = source["source_table"]
    if header[0] != "Criterion" or header.count(column) != 1:
        raise ValueError("Unknown or ambiguous assessment source column.")
    members = group["clip_ids"]
    if members != source["source_member_ids"].get(column):
        raise ValueError("Assessment clips differ from the named source column.")
    short_screen = source.get("sample_scope", "").startswith("Samples 01 and 03 ")
    if short_screen and (group["scope"] != "excerpt-group" or
                         sorted(clips[key]["sample_number"] for key in members) != [1, 3]):
        raise ValueError("The short screen grades only samples 01 and 03.")
    position = header.index(column)
    maximum = group["score_max"]
    if type(maximum) is not int or maximum < 1 or (short_screen and maximum != 5):
        raise ValueError("Invalid scale for the source table.")
    scores = {}
    for row in rows:
        if len(row) != len(header) or row[0] in scores:
            raise ValueError("Invalid or duplicate criterion in the source table.")
        cell = row[position]
        score = None
        if cell != "Not reported":
            numerator, _, denominator = cell.partition("/")
            if not numerator.isdecimal() or denominator != str(maximum) or not 1 <= int(numerator) <= maximum:
                raise ValueError("Invalid score in the source table.")
            score = int(numerator)
        scores[row[0]] = score
    if (short_screen and len(scores) != 7) or scores != group["scores"]:
        raise ValueError("Assessment scores differ from the named source column.")


def read_listening_set(manifest_path: Path) -> tuple[dict, dict]:
    """Read saved scores at their original scope and check every local clip and source record."""
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    clips = {}
    for clip in manifest["clips"]:
        key = clip["id"]
        if key in clips:
            raise ValueError(f"Duplicate clip ID: {key}")
        if clip["role"] not in {"assistant", "caller"}:
            raise ValueError("Unknown recording role.")
        path = manifest_path.parent / clip["file"]
        clips[key] = {**clip, "path": path, **inspect_wav(path, clip["sha256"])}
    for group in manifest["assessments"]:
        members = group["clip_ids"]
        if len(members) != len(set(members)) or any(key not in clips for key in members):
            raise ValueError("Grade references an unknown or repeated clip.")
        if any(clips[key]["role"] != "assistant" for key in members):
            raise ValueError("An assistant grade cannot be assigned to caller audio.")
        scope = group["scope"]
        if (scope not in {"clip", "excerpt-group", "voice-level"} or
                (scope == "clip" and len(members) != 1) or (scope == "excerpt-group" and len(members) < 2)):
            raise ValueError("The number of associated clips does not match the assessment scope.")
        record = manifest_path.parent / group["source_file"]
        raw = record.read_bytes()
        if hashlib.sha256(raw).hexdigest() != group["source_sha256"]:
            raise ValueError("Saved assessment source changed.")
        if record.suffix == ".json" or "source_entry" in group or "source_column" in group:
            source = json.loads(raw)
            if "source_table" in source or "source_column" in group:
                _verify_score_column(source, group, clips)
            elif "screen" in source or "source_entry" in group:
                entry = source.get(group.get("source_entry"))
                fields = ("scope", "clip_ids", "scale_max", "scores")
                if (not isinstance(entry, dict) or source.get("configuration") != group["id"] or
                        any(group[key] != entry[key] for key in fields)):
                    raise ValueError("Assessment configuration, members or scores differ from the source entry.")
    return manifest, clips
