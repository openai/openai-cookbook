"""Score saved transcripts against human references, without making model calls."""

import argparse
import hashlib
import json
import math
import sys
import unicodedata
from importlib.metadata import version
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import duration, normalize_audio, save_json  # noqa: E402


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def normalized(text):
    """Ignore case/punctuation; retain fillers, repetitions, and numeral spelling."""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = text.replace("’", "'").replace("‘", "'")
    return " ".join(
        "".join(
            "" if c == "'" else " " if unicodedata.category(c).startswith("P") else c
            for c in text
        ).split()
    )


def check_rows(rows, length, text=True):
    if not isinstance(rows, list):
        raise ValueError("segments must be a list.")
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Every segment must be an object.")
        a, b = row.get("start"), row.get("end")
        if not all(type(v) in (int, float) and math.isfinite(v) for v in (a, b)):
            raise ValueError("Timestamps must be finite numbers.")
        if not 0 <= a < b <= length:
            raise ValueError(
                "Segment timestamps must lie within the reference duration."
            )
        if not isinstance(row.get("speaker"), str) or not row["speaker"].strip():
            raise ValueError("Every segment needs a nonempty speaker label.")
        if text and not isinstance(row.get("text"), str):
            raise ValueError("Every transcript segment needs text.")
    return sorted(rows, key=lambda s: (s["start"], s["end"]))


def check_document(document, length, reference=False, allow_partial=False):
    if not isinstance(document, dict):
        raise ValueError("Expected a JSON object with a segments list.")
    if "duration_seconds" in document and document["duration_seconds"] != length:
        raise ValueError(
            "Reference and prediction durations differ; use the same audio span."
        )
    status = document.get("status", "provided")
    if not reference and status not in ("complete", "provided") and not allow_partial:
        raise ValueError(
            "Prediction is not complete. Use --allow-partial to score the full reference anyway."
        )
    result = {
        "status": status,
        "segments": check_rows(document.get("segments"), length),
    }
    if reference and "diarization_segments" in document:
        result["diarization_segments"] = check_rows(
            document["diarization_segments"], length, text=False
        )
    return result


def annotation(rows):
    from pyannote.core import Annotation, Segment

    result = Annotation(uri="recording")
    for i, row in enumerate(rows):
        result[Segment(row["start"], row["end"]), i] = row["speaker"]
    # Union intersecting intervals from the same speaker without filling gaps.
    return result.support()


def score(reference, hypothesis, length, collar=0.0, skip_overlap=False):
    import jiwer
    from pyannote.core import Segment, Timeline

    rtext = normalized(" ".join(s["text"] for s in reference["segments"]))
    htext = normalized(" ".join(s["text"] for s in hypothesis["segments"]))
    words = jiwer.process_words(rtext, htext)
    count = words.hits + words.substitutions + words.deletions
    r = annotation(reference.get("diarization_segments", reference["segments"]))
    h = annotation(hypothesis["segments"])
    uem = Timeline([Segment(0, length)], uri="recording")
    exact = score_der(r, h, uem, 0.0, skip_overlap)
    tolerant = score_der(r, h, uem, 0.25, skip_overlap)
    selected = (
        exact
        if collar == 0
        else tolerant
        if collar == 0.25
        else score_der(r, h, uem, collar, skip_overlap)
    )
    return {
        "wer": {
            "rate": (words.substitutions + words.deletions + words.insertions) / count
            if count
            else None,
            "reference_words": count,
            "substitutions": words.substitutions,
            "deletions": words.deletions,
            "insertions": words.insertions,
            "hits": words.hits,
        },
        "der_exact": exact,
        "der_250ms": tolerant,
        # Preserve the original selected-collar fields for existing consumers.
        "der": selected,
        "speaker_mapping": selected["speaker_mapping"],
        "word_alignment": [
            {
                "operation": chunk.type,
                "reference": words.references[0][
                    chunk.ref_start_idx : chunk.ref_end_idx
                ],
                "prediction": words.hypotheses[0][
                    chunk.hyp_start_idx : chunk.hyp_end_idx
                ],
            }
            for chunk in words.alignments[0]
        ],
    }


def score_der(r, h, uem, collar, skip_overlap):
    from pyannote.metrics.diarization import DiarizationErrorRate

    # pyannote defines the full collar width; the CLI accepts seconds per side.
    metric = DiarizationErrorRate(collar=2 * collar, skip_overlap=skip_overlap)
    components = metric(r, h, uem=uem, detailed=True)
    cropped_r, cropped_h, scored_uem = metric.uemify(
        r, h, uem=uem, collar=2 * collar, skip_overlap=skip_overlap, returns_uem=True
    )
    mapping = metric.optimal_mapping(cropped_r, cropped_h, uem=scored_uem)
    total = float(components["total"])
    errors = {
        name: float(components[key])
        for name, key in (
            ("miss_seconds", "missed detection"),
            ("false_alarm_seconds", "false alarm"),
            ("confusion_seconds", "confusion"),
        )
    }
    return {
        "rate": sum(errors.values()) / total if total else None,
        "reference_speaker_seconds": total,
        **errors,
        "collar_seconds_per_side": collar,
        "score_overlap": not skip_overlap,
        "speaker_mapping": mapping,
    }


def load_run(folder):
    folder = Path(folder)
    final = read(folder / "transcript.json")
    drafts = []
    complete = final.get("status") == "complete"
    for window in final.get("windows", []):
        path = folder / f"window-{window['window']:03d}" / "draft.json"
        if not path.exists():
            complete = False
            continue
        for s in read(path)["segments"]:
            drafts.append(
                {
                    **s,
                    "start": s["start"] + window["start"],
                    "end": s["end"] + window["start"],
                }
            )
    draft = {"segments": drafts, "status": "complete" if complete else "partial"}
    return final, draft if final.get("windows") else None


def evaluate(
    reference, final, draft=None, *, collar=0, skip_overlap=False, allow_partial=False
):
    length = reference.get("duration_seconds")
    if type(length) not in (int, float) or not math.isfinite(length) or length <= 0:
        raise ValueError(
            "Reference needs a positive duration_seconds for the full scoring span."
        )
    if not math.isfinite(collar) or collar < 0:
        raise ValueError("Collar must be finite and nonnegative.")
    r = check_document(reference, length, reference=True)
    result = {
        "label": reference.get("label", "Diarization comparison"),
        "duration_seconds": length,
        "settings": {
            "collar_seconds_per_side": collar,
            "der_graders": {"der_exact": 0.0, "der_250ms": 0.25},
            "transcript_display_mapping": "der_exact",
            "score_overlap": not skip_overlap,
            "speaker_mapping_scope": "one optimal mapping per prediction and DER grader over that grader's scored regions",
            "wer_normalization": "NFKC, casefold, remove apostrophes, other punctuation to spaces, collapse whitespace",
            "word_order": "segment start then end; input order breaks ties; words within each segment are unchanged",
            "jiwer_version": version("jiwer"),
            "pyannote_metrics_version": version("pyannote.metrics"),
        },
        "reference": r,
        "predictions": {},
        "metrics": {},
        "warnings": [],
        "reference_source": reference.get("source", {"kind": "user_supplied"}),
    }
    for name, document in (("draft", draft), ("final", final)):
        if document is None:
            continue
        checked = check_document(document, length, allow_partial=allow_partial)
        result["predictions"][name] = checked
        result["metrics"][name] = score(r, checked, length, collar, skip_overlap)
        if checked["status"] not in ("complete", "provided"):
            result["warnings"].append(
                f"{name}: {checked['status']}; scored against the FULL reference, including unprocessed audio."
            )
    return result


def render_report(result, audio=False):
    template = Path(__file__).with_name("report.html").read_text(encoding="utf-8")
    # A transcript must not be able to terminate the JSON script element.
    payload = (
        json.dumps(result, ensure_ascii=True, allow_nan=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    # Insert the payload last so marker text in transcript data stays literal.
    return template.replace(
        "__AUDIO__",
        '<audio id="audio" controls preload="metadata" src="audio.wav"></audio>'
        if audio
        else '<p class="muted">Add --audio recording.wav when generating this report to enable playback.</p>',
    ).replace("__DATA__", payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--run", type=Path, help="A diarize.py output directory.")
    source.add_argument(
        "--prediction",
        type=Path,
        help="A saved transcript JSON with recording-relative times.",
    )
    parser.add_argument(
        "--draft", type=Path, help="Optional draft JSON, with --prediction."
    )
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument(
        "--audio",
        type=Path,
        help="Optional matching audio; copied as WAV into the report.",
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--collar",
        type=float,
        default=0,
        help="Optional custom collar for the legacy der field. Exact and ±250 ms DER are always scored.",
    )
    parser.add_argument(
        "--skip-overlap",
        action="store_true",
        help="Exclude reference overlap from DER.",
    )
    parser.add_argument("--allow-partial", action="store_true")
    args = parser.parse_args()
    if args.run and args.draft:
        parser.error(
            "--draft applies only to --prediction; --run collects drafts automatically."
        )
    if args.out.exists():
        parser.error("Choose a new output directory.")
    reference = read(args.reference)
    final, draft = (
        load_run(args.run)
        if args.run
        else (read(args.prediction), read(args.draft) if args.draft else None)
    )
    result = evaluate(
        reference,
        final,
        draft,
        collar=args.collar,
        skip_overlap=args.skip_overlap,
        allow_partial=args.allow_partial,
    )
    audio = normalize_audio(args.audio) if args.audio else None
    if audio is not None:
        if abs(duration(audio) - result["duration_seconds"]) > 0.001:
            raise ValueError("Audio and reference durations differ.")
        expected = final.get("audio_sha256")
        if expected and hashlib.sha256(audio).hexdigest() != expected:
            raise ValueError(
                "Audio hash differs from the recording used for inference."
            )
    inputs = {"reference": args.reference}
    if args.run:
        inputs["prediction"] = args.run / "transcript.json"
        for path in sorted(args.run.glob("window-*/draft.json")):
            inputs[str(path.relative_to(args.run))] = path
    else:
        inputs["prediction"] = args.prediction
        if args.draft:
            inputs["draft"] = args.draft
    result["inputs"] = {
        name: {"file": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
        for name, p in inputs.items()
    }
    if audio is not None:
        result["audio_sha256"] = hashlib.sha256(audio).hexdigest()
    args.out.mkdir(mode=0o700, parents=True)
    if audio is not None:
        (args.out / "audio.wav").write_bytes(audio)
    save_json(args.out / "metrics.json", result)
    (args.out / "report.html").write_text(
        render_report(result, audio is not None), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "report": str(args.out / "report.html"),
                "metrics": {
                    name: {
                        "wer": m["wer"],
                        "der_exact": m["der_exact"],
                        "der_250ms": m["der_250ms"],
                    }
                    for name, m in result["metrics"].items()
                },
                "warnings": result["warnings"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
