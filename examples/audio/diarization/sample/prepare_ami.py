"""Convert local AMI human annotations and RTTM into an evaluation reference."""

import argparse
import hashlib
import json
import math
import re
import zipfile
from pathlib import Path

from defusedxml import ElementTree as ET

NS = "{http://nite.sourceforge.net/}"


def read_xml(archive, name):
    """Read one local annotation member without extracting files or expanding entities."""
    with archive.open(name) as member:
        data = member.read(16 * 1024 * 1024 + 1)
    if len(data) > 16 * 1024 * 1024:
        raise ValueError("Annotation member exceeds 16 MiB.")
    return ET.fromstring(data)


def prepare(annotations, rttm, meeting_id, start, end, uem):
    if not all(math.isfinite(x) for x in (start, end)) or not 0 <= start < end:
        raise ValueError("Choose finite times with 0 <= start < end.")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", meeting_id):
        raise ValueError("Invalid meeting ID.")
    covered_until = start
    regions = []
    for line in Path(uem).read_text().splitlines():
        row = line.split()
        if row and row[0] == meeting_id:
            regions.append((float(row[2]), float(row[3])))
    for a, b in sorted(regions):
        if a <= covered_until < b:
            covered_until = b
    if covered_until < end:
        raise ValueError(
            "The requested span is not fully inside the corpus UEM scoring region."
        )
    turns = []
    untimed = 0
    with zipfile.ZipFile(annotations) as archive:
        meeting = next(
            m
            for m in read_xml(archive, "corpusResources/meetings.xml")
            if m.get("observation") == meeting_id
        )
        for speaker in meeting:
            agent, label = speaker.get("nxt_agent"), speaker.get("global_name")
            nodes = list(read_xml(archive, f"words/{meeting_id}.{agent}.words.xml"))
            positions = {w.get(NS + "id"): i for i, w in enumerate(nodes)}
            timed = {}
            for i, w in enumerate(nodes):
                if w.tag != "w" or w.get("punc") or not (w.text or "").strip():
                    continue
                if w.get("starttime") is None or w.get("endtime") is None:
                    untimed += 1
                    continue
                a, b = float(w.get("starttime")), float(w.get("endtime"))
                if b > a and b > start and a < end:
                    timed[i] = {
                        "start": max(a, start) - start,
                        "end": min(b, end) - start,
                        "speaker": label,
                        "text": w.text.strip(),
                    }
            used = set()
            segments = read_xml(archive, f"segments/{meeting_id}.{agent}.segments.xml")
            for segment in segments:
                indexes = []
                for child in segment:
                    ids = re.findall(r"id\(([^)]+)\)", child.get("href", ""))
                    if ids:
                        indexes.extend(range(positions[ids[0]], positions[ids[-1]] + 1))
                chosen = [i for i in indexes if i in timed]
                if used.intersection(chosen) or len(chosen) != len(set(chosen)):
                    raise ValueError("Human annotation repeats a lexical word.")
                used.update(chosen)
                words = [timed[i] for i in chosen]
                if words:
                    turns.append(
                        {
                            "speaker": label,
                            "start": min(w["start"] for w in words),
                            "end": max(w["end"] for w in words),
                            "text": " ".join(w["text"] for w in words),
                        }
                    )
            turns.extend(timed[i] for i in sorted(set(timed) - used))
    intervals = []
    for line in Path(rttm).read_text().splitlines():
        row = line.split()
        if not row or row[0].startswith("#"):
            continue
        if row[0] != "SPEAKER" or len(row) < 8:
            raise ValueError("Expected SPEAKER rows in the reference RTTM.")
        if row[1] != meeting_id:
            continue
        a, b = float(row[3]), float(row[3]) + float(row[4])
        if b > start and a < end:
            intervals.append(
                {
                    "speaker": row[7],
                    "start": max(a, start) - start,
                    "end": min(b, end) - start,
                }
            )
    if not turns or not intervals:
        raise ValueError(
            "No human words or RTTM speech found for this meeting and span."
        )
    return {
        "label": f"AMI {meeting_id} · {start:g}–{end:g} s of the original recording",
        "duration_seconds": end - start,
        "segments": sorted(turns, key=lambda s: (s["start"], s["end"], s["speaker"])),
        "diarization_segments": intervals,
        "source": {
            "kind": "AMI human word and utterance XML plus supplied reference RTTM",
            "meeting": meeting_id,
            "original_start_seconds": start,
            "original_end_seconds": end,
            "annotations_sha256": hashlib.sha256(
                Path(annotations).read_bytes()
            ).hexdigest(),
            "rttm_sha256": hashlib.sha256(Path(rttm).read_bytes()).hexdigest(),
            "uem_sha256": hashlib.sha256(Path(uem).read_bytes()).hexdigest(),
            "untimed_lexical_words_in_whole_meeting_excluded": untimed,
            "boundary_words": "Words intersecting the requested span are retained in full.",
            "scoring_span": "Full cropped span, verified inside the supplied corpus UEM region.",
        },
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--annotations", type=Path, required=True, help="Local AMI annotations.zip."
    )
    p.add_argument(
        "--rttm",
        type=Path,
        required=True,
        help="Human reference RTTM for this meeting.",
    )
    p.add_argument("--meeting", required=True)
    p.add_argument(
        "--uem", type=Path, required=True, help="Corpus evaluation-region file."
    )
    p.add_argument("--start", type=float, required=True)
    p.add_argument("--end", type=float, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    if a.out.exists():
        p.error("Choose a new output file.")
    result = prepare(a.annotations, a.rttm, a.meeting, a.start, a.end, a.uem)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(a.out)


if __name__ == "__main__":
    main()
