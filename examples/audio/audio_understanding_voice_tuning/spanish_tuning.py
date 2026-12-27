"""Improve a voice description using blind listening evidence and bounded rounds.

No calls run on import. Each candidate is a new voice draw; the saved article
example is never used as a set of desired answers or overwritten by this loop.
"""
from copy import deepcopy
from datetime import datetime, timezone
from difflib import SequenceMatcher
from io import BytesIO
import json
from pathlib import Path
import re
import unicodedata
import wave

from conversation_eval import write_json
from helpers import ptv_request
from live_audio import assess, create_voice, live_websocket_client, render_passage
from recorded_audio import inspect_wav


DIMENSIONS = ("accentFit", "naturalness", "pace", "clarity", "consistency")
DEFAULT_TARGETS = dict(zip(DIMENSIONS, (5, 4, 4, 4, 4), strict=True))
WINDOW_SECONDS = 25


def reading_coverage(passage, transcript):
    """Check long-passage coverage without treating every ASR difference as a cut-off."""
    def words(text):
        return re.findall(r"\w+", unicodedata.normalize("NFC", text).casefold())
    expected, heard = words(passage), words(transcript)
    if not expected or not heard:
        raise ValueError("Expected a nonempty passage and transcript.")
    row = list(range(len(heard) + 1))
    for i, word in enumerate(expected, 1):
        previous, row[0] = row[0], i
        for j, other in enumerate(heard, 1):
            old = row[j]
            row[j] = min(row[j] + 1, row[j - 1] + 1, previous + (word != other))
            previous = old
    edits = row[-1]
    changes, longest_missing = [], 0
    for op, a, b, c, d in SequenceMatcher(a=expected, b=heard, autojunk=False).get_opcodes():
        if op != "equal":
            changes.append({"expected": " ".join(expected[a:b]), "heard": " ".join(heard[c:d])})
            if op in ("delete", "replace"):
                longest_missing = max(longest_missing, b - a)
    ending = min(10, len(expected))
    tail_matches = heard[-ending:] == expected[-ending:]
    error_rate = edits / len(expected)
    return {
        "expected_words": len(expected), "transcribed_words": len(heard),
        "word_error_rate": error_rate, "max_word_error_rate": 0.02,
        "longest_missing_or_replaced_span": longest_missing, "max_missing_or_replaced_span": 2,
        "ending_matches": tail_matches, "ending_words": ending, "differences": changes,
        "accepted": error_rate <= 0.02 and longest_missing <= 2 and tail_matches,
        "note": "A transcript checks content coverage, not pronunciation. Small differences remain visible for review.",
    }


def check_reading(wav, *, model, passage, destination):
    """Persist the blind transcript and coverage check before accepting or rejecting it."""
    transcript = assess([("Recording", wav)], model=model,
                        instructions="Transcribe only what you hear, in the spoken language. Mark unclear spans.",
                        task="Transcribe this recording.")
    destination = Path(destination)
    (destination / "transcript.txt").write_text(transcript, encoding="utf-8")
    coverage = reading_coverage(passage, transcript)
    write_json(destination / "reading-check.json", coverage)
    if not coverage["accepted"]:
        raise ValueError("Reading coverage needs review; see transcript.txt and reading-check.json.")
    return transcript


def excerpt_ranges(duration):
    """Three non-overlapping windows, located from each new recording's duration."""
    if duration < 3 * WINDOW_SECONDS:
        raise ValueError("Use a complete passage lasting at least 75 seconds for three excerpts.")
    starts = (0, (duration - WINDOW_SECONDS) / 2, duration - WINDOW_SECONDS)
    return [(start, start + WINDOW_SECONDS) for start in starts]


def read_excerpt(path, start, end):
    with wave.open(str(path), "rb") as recording:
        rate = recording.getframerate()
        first, last = round(start * rate), round(end * rate)
        if not 0 <= first < last <= recording.getnframes():
            raise ValueError("Excerpt is outside the recording.")
        recording.setpos(first)
        frames = recording.readframes(last - first)
        output = BytesIO()
        with wave.open(output, "wb") as excerpt:
            excerpt.setparams(recording.getparams())
            excerpt.writeframes(frames)
    return output.getvalue()


def validate_review(review, seconds):
    for key in DIMENSIONS:
        value = review[key]["score"]
        if value is not None and (type(value) is not int or not 1 <= value <= 5):
            raise ValueError("Expected an integer score from 1 to 5, or null.")
        if not isinstance(review[key]["reason"], str) or not review[key]["reason"].strip():
            raise ValueError("Every criterion needs an explanation.")
    for evidence in review["evidence"]:
        timestamp = evidence["seconds"]
        if (type(timestamp) not in (int, float) or not 0 <= timestamp < seconds
                or not evidence["observation"].strip() or not evidence["quote"].strip()):
            raise ValueError("Evidence needs a valid excerpt timestamp, quote and observation.")
    return review


def grade_recording(path, *, evaluation, rubric, model, destination, ranges=None):
    """Names, descriptions and earlier grades never enter the audio judge request."""
    path, destination = Path(path), Path(destination)
    info = inspect_wav(path)
    ranges = excerpt_ranges(info["duration_seconds"]) if ranges is None else ranges
    if len(ranges) != 3:
        raise ValueError("Grade all three excerpts.")
    destination.mkdir(parents=True, exist_ok=False)
    write_json(destination / "settings.json", {
        "source_sha256": info["sha256"], "model": model, "rubric": rubric,
        "task": evaluation["task"], "schema": evaluation["schema"], "ranges": ranges,
    })
    windows = []
    for index, (start, end) in enumerate(ranges):
        wav = read_excerpt(path, start, end)
        (destination / f"excerpt-{index}.wav").write_bytes(wav)
        review = assess([("Recording", wav)], instructions=rubric,
                        task=evaluation["task"], model=model, schema=evaluation["schema"])
        # Preserve the response even when validation fails.
        window = {"start": start, "end": end, "review": review}
        write_json(destination / f"excerpt-{index}.json", window)
        validate_review(review, end - start)
        windows.append(window)
    return windows


def score_summary(candidate):
    windows = candidate["windows"]
    if len(windows) != 3:
        raise ValueError("Three complete excerpt assessments are required.")
    means, minima = {}, {}
    for key in DIMENSIONS:
        scores = [window["review"][key]["score"] for window in windows]
        if any(value is None for value in scores):
            return None
        means[key], minima[key] = sum(scores) / 3, min(scores)
    return {"mean": means, "minimum": minima}


def reaches_target(candidate, targets):
    scores = score_summary(candidate)
    return scores is not None and all(scores["minimum"][key] >= targets[key] for key in DIMENSIONS)


def improves(candidate, best):
    """Keep a gain only if no criterion's mean or lowest excerpt score falls."""
    new, old = score_summary(candidate), score_summary(best)
    if new is None or old is None:
        return False
    deltas = [new[stat][key] - old[stat][key] for stat in ("mean", "minimum") for key in DIMENSIONS]
    return min(deltas) >= -1e-9 and max(deltas) > 1e-9


def selection_reason(candidate, best):
    new, old = score_summary(candidate), score_summary(best)
    if new is None:
        return "Not retained: at least one excerpt judgment is unknown."
    regressions = [f"{key} {stat}" for stat in ("mean", "minimum") for key in DIMENSIONS
                   if new[stat][key] < old[stat][key] - 1e-9]
    if regressions:
        return "Not retained: lower " + ", ".join(regressions) + "."
    if not improves(candidate, best):
        return "Not retained: no criterion improved."
    gains = [key for key in DIMENSIONS if any(new[stat][key] > old[stat][key] + 1e-9 for stat in ("mean", "minimum"))]
    return "Retained: improved " + ", ".join(gains) + "; no criterion declined."


def proposal_schema():
    def obj(fields):
        return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}
    return obj({
        "decision": {"type": "string", "enum": ["edit", "keep", "insufficient_evidence"]},
        "edits": {"type": "array", "maxItems": 3, "items": obj({
            "before": {"type": "string"}, "after": {"type": "string"},
            "criterion": {"type": "string", "enum": list(DIMENSIONS)},
            "window_index": {"type": "integer", "minimum": 0, "maximum": 2},
            "evidence_index": {"type": "integer", "minimum": 0},
            "rationale": {"type": "string"},
        })},
        "reason": {"type": "string"},
    })


def apply_edits(description, proposal, candidate, targets):
    """Validate citations and literal text replacements before creating any voice."""
    decision, edits = proposal["decision"], proposal["edits"]
    if decision not in ("edit", "keep", "insufficient_evidence"):
        raise ValueError("Unknown proposal decision.")
    if not isinstance(edits, list) or len(edits) > 3 or bool(edits) != (decision == "edit"):
        raise ValueError("Only an edit decision can contain one to three replacements.")
    if not isinstance(proposal["reason"], str) or not proposal["reason"].strip():
        raise ValueError("Explain the proposal decision.")
    for edit in edits:
        key, index = edit["criterion"], edit["window_index"]
        if key not in DIMENSIONS or type(index) is not int or not 0 <= index < 3:
            raise ValueError("Cite a known criterion and excerpt.")
        window = candidate["windows"][index]
        score = window["review"][key]["score"]
        if score is None or score >= targets[key]:
            raise ValueError("Each edit must address a criterion below its target in the cited excerpt.")
        evidence_index = edit["evidence_index"]
        evidence = window["review"]["evidence"]
        if type(evidence_index) is not int or not 0 <= evidence_index < len(evidence):
            raise ValueError("An edit must cite existing audio evidence.")
        validate_review(window["review"], window["end"] - window["start"])
        before, after = edit["before"], edit["after"]
        if (not all(isinstance(x, str) and x.strip() for x in (before, after, edit["rationale"]))
                or description.count(before) != 1 or before == after):
            raise ValueError("Each replacement must match one exact phrase and make a real change.")
        description = description.replace(before, after, 1)
        if len(description) > 4000:
            raise ValueError("Keep the voice description under 4,000 characters.")
    return description


def propose_description(best, *, brief, targets, model, instructions, history, destination):
    """A separate text proposal sees findings plus the prompt, after blind grading."""
    from live_audio import _key, _post
    task = {
        "brief": brief, "targets": targets, "description": best["description"],
        "audio_assessments": best["windows"], "previous_attempts": history,
    }
    request = {
        "model": model, "store": False, "instructions": instructions,
        "input": [{"role": "user", "content": [{"type": "input_text", "text": json.dumps(task, ensure_ascii=False)}]}],
        "text": {"format": {"type": "json_schema", "name": "voice_description_edit",
                            "strict": True, "schema": proposal_schema()}},
    }
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    write_json(destination / "request.json", request)
    response = _post("/v1/responses", request, _key(for_evaluation=True))
    if response.get("status") != "completed":
        raise RuntimeError("Description proposal did not complete.")
    parts = [p for item in response.get("output", []) if item.get("type") == "message" for p in item.get("content", [])]
    if any(p.get("type") == "refusal" for p in parts):
        raise RuntimeError("Description proposal was declined.")
    proposal = json.loads("".join(p["text"] for p in parts if p.get("type") == "output_text"))
    write_json(destination / "proposal.json", proposal)
    apply_edits(best["description"], proposal, best, targets)
    return proposal


def run_voice_tuning(study, *, destination, rubric, proposal_instructions, evaluator_model,
                     live_model, baseline_description=None, baseline_voice_id=None,
                     max_rounds=5, patience=2, targets=None):
    """Record one baseline, then improve the best retained voice within a round budget.

    The source voice is never modified. An imported voice needs its own exact
    description; future candidates use the shared creation hint from the study.
    Existing destinations are never overwritten, including partially failed runs.
    """
    if not all(isinstance(s, str) and s.strip() for s in (rubric, proposal_instructions, evaluator_model, live_model)):
        raise ValueError("Supply both prompts and model settings before a live run.")
    if type(max_rounds) is not int or not 1 <= max_rounds <= 20 or type(patience) is not int or not 1 <= patience <= max_rounds:
        raise ValueError("Use 1–20 revision rounds and a patience between 1 and max_rounds.")
    targets = deepcopy(DEFAULT_TARGETS if targets is None else targets)
    if set(targets) != set(DIMENSIONS) or any(type(v) is not int or not 1 <= v <= 5 for v in targets.values()):
        raise ValueError("Specify a 1–5 target for every criterion.")
    if baseline_voice_id is not None and (not isinstance(baseline_voice_id, str) or not baseline_voice_id.startswith("voice_")
                                        or not baseline_description):
        raise ValueError("An existing saved voice needs its voice ID and original description.")
    description = baseline_description if baseline_description is not None else study["clips"][0]["description"]
    if not isinstance(description, str) or not description.strip() or len(description) > 4000:
        raise ValueError("Supply a nonempty baseline description under 4,000 characters.")
    root = Path(destination)
    if root.exists():
        raise FileExistsError(root)
    live_websocket_client()
    root.mkdir(parents=True, exist_ok=False)
    config = {
        "brief": study["brief"], "passage": study["passage"], "generation": deepcopy(study["generation"]),
        "evaluation": deepcopy(study["evaluation"]), "rubric": rubric, "proposal_instructions": proposal_instructions,
        "live_model": live_model, "evaluator_model": evaluator_model, "proposal_model": evaluator_model,
        "baseline_description": description, "baseline_voice_id": baseline_voice_id,
        "targets": targets, "max_rounds": max_rounds, "patience": patience,
        "selection": "Improve at least one mean or minimum excerpt score, with no decrease in any other.",
        "window_policy": "Three 25-second excerpts: beginning, midpoint, end of each recording.",
        "validation": "Development judgments only; human review and fresh passages remain pending.",
    }
    # Freeze the actual model used, including any caller override.
    config["generation"]["model"] = live_model
    config["evaluation"]["model"] = evaluator_model
    state = {"status": "running", "started_at": datetime.now(timezone.utc).isoformat(),
             "config": config, "rounds": [], "best_round": None, "stop_reason": None}
    write_json(root / "run.json", state)

    def capture(number, prompt, parent, proposal, voice_id=None):
        folder = root / f"round-{number:02d}"
        folder.mkdir()
        record = {"round": number, "parent_round": parent, "description": prompt, "proposal": proposal,
                  "origin": "existing_voice" if voice_id else "generated", "status": "creating",
                  "creation_request": None if voice_id else ptv_request(f"Spanish round {number}", prompt, study["generation"]["script_hint"])}
        write_json(folder / "candidate.json", record)
        if voice_id is None:
            voice_id = create_voice(prompt, name=f"Spanish round {number}", script_hint=study["generation"]["script_hint"])
        record.update(voice_id=voice_id, status="recording")
        write_json(folder / "candidate.json", record)
        wav = render_passage(study["passage"], voice=voice_id, model=live_model,
                             instructions=study["generation"]["session_instructions"], max_seconds=300)
        path = folder / "recording.wav"
        path.write_bytes(wav)
        record.update(audio=path.relative_to(root).as_posix(), status="checking_reading", **inspect_wav(path))
        write_json(folder / "candidate.json", record)
        transcript = check_reading(wav, model=evaluator_model, passage=study["passage"], destination=folder)
        record.update(transcript=transcript, status="grading")
        write_json(folder / "candidate.json", record)
        record["windows"] = grade_recording(path, evaluation=study["evaluation"], rubric=rubric,
                                            model=evaluator_model, destination=folder / "assessment")
        record.update(status="complete", scores=score_summary(record))
        write_json(folder / "candidate.json", record)
        return record

    try:
        best = capture(0, description, None, None, baseline_voice_id)
        best["retained"] = best["scores"] is not None
        best["decision_reason"] = "Baseline reference." if best["retained"] else "Baseline judgments are incomplete; review the evidence."
        state["rounds"].append(best)
        state["best_round"] = 0 if best["retained"] else None
        write_json(root / "run.json", state)
        stale = 0
        seen = {description}
        for number in range(1, max_rounds + 1):
            if best["scores"] is None:
                state["stop_reason"] = "insufficient_evidence"
                break
            if reaches_target(best, targets):
                state["stop_reason"] = "target_reached"
                break
            history = [{key: r[key] for key in ("round", "description", "scores", "retained")} for r in state["rounds"]]
            proposal = propose_description(best, brief=study["brief"], targets=targets, model=evaluator_model,
                                           instructions=proposal_instructions, history=history,
                                           destination=root / f"proposal-{number:02d}")
            revised = apply_edits(best["description"], proposal, best, targets)
            if proposal["decision"] != "edit":
                state["stop_reason"] = "no_supported_edit" if proposal["decision"] == "keep" else "insufficient_evidence"
                break
            if revised in seen:
                state["stop_reason"] = "repeated_description"
                break
            seen.add(revised)
            candidate = capture(number, revised, best["round"], proposal)
            candidate["retained"] = improves(candidate, best)
            candidate["decision_reason"] = selection_reason(candidate, best)
            state["rounds"].append(candidate)
            if candidate["retained"]:
                best, stale = candidate, 0
                state["best_round"] = number
            else:
                stale += 1
            write_json(root / "run.json", state)
            if candidate["scores"] is None:
                state["stop_reason"] = "insufficient_evidence"
                break
            if reaches_target(best, targets):
                state["stop_reason"] = "target_reached"
                break
            if stale >= patience:
                state["stop_reason"] = "no_further_improvement"
                break
        state["stop_reason"] = state["stop_reason"] or "round_limit"
        state["status"] = "complete"
    except Exception as error:
        state.update(status="failed", stop_reason="error", error=f"{type(error).__name__}: {error}")
        write_json(root / "run.json", state)
        raise
    write_json(root / "run.json", state)
    return state
