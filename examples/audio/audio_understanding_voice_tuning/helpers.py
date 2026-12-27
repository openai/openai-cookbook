"""Request construction, input validation and comparison of recorded pronunciation assessments."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import math
from pathlib import Path
import re
from typing import Any
import unicodedata

from recorded_audio import inspect_wav

def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _text(value: Any, *, maximum: int = 900) -> None:
    _require(isinstance(value, str) and bool(value.strip()) and len(value) <= maximum,
             "Expected nonempty bounded text.")


def _object(properties: dict) -> dict:
    return {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}


TEXT = {"type": "string"}
NULLABLE_TEXT = {"type": ["string", "null"]}


def _enum(*values: str | int) -> dict:
    return {"type": "integer" if isinstance(values[0], int) else "string", "enum": list(values)}


HINDI_SCHEMA = _object({
    "targetName": TEXT,
    "pronunciation": _object({
        "overallVerdict": _enum("no_clear_issue", "review_recommended", "uncertain", "target_missing"),
        "summary": TEXT, "audibleOccurrences": _enum("none", "one", "two", "more_than_two", "uncertain"),
        "consistency": TEXT,
        "occurrences": {"type": "array", "minItems": 2, "maxItems": 2, "items": _object({
            "occurrence": _enum(1, 2),
            "verdict": _enum("consistent_with_reference", "possible_deviation", "uncertain", "not_audible"),
            "heardForm": NULLABLE_TEXT, "evidence": TEXT, "coaching": NULLABLE_TEXT})},
    }),
    "accent": _object({"hindiSpeechAudible": _enum("yes", "no", "uncertain"),
                       "overall": _enum("appropriate", "possible_issue", "uncertain"),
                       "articulation": TEXT, "rhythmIntonation": TEXT,
                       "intelligibility": TEXT, "coaching": NULLABLE_TEXT}),
    "limitations": {"type": "array", "minItems": 1, "maxItems": 4, "items": TEXT},
    "gptLiveInstruction": NULLABLE_TEXT,
})


def _validate_schema(value: Any, schema: dict) -> None:
    actual = ("null" if value is None else "boolean" if isinstance(value, bool) else
              "integer" if isinstance(value, int) else "array" if isinstance(value, list) else
              "object" if isinstance(value, dict) else "string" if isinstance(value, str) else "number")
    expected = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
    _require(actual in expected, f"Expected {expected}; got {actual}.")
    if "enum" in schema:
        _require(value in schema["enum"], "Invalid enumerated value.")
    if actual == "string":
        _text(value)
    if actual == "object":
        _require(set(value) == set(schema["properties"]), "Missing or unexpected feedback keys.")
        for key, child in schema["properties"].items():
            _validate_schema(value[key], child)
    if actual == "array":
        _require(schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", math.inf),
                 "Invalid array length.")
        for item in value:
            _validate_schema(item, schema["items"])


def validate_cue(cue: Any) -> str:
    """Count Unicode code points and whitespace-separated words; never rewrite."""
    _text(cue, maximum=110)
    _require(len(cue.split()) <= 8 and not re.search(r"[\r\n]", cue),
             "Correction must be one line of at most eight words.")
    return cue


def schema_for_occurrences(schema: dict, expected: int, *, target_name: str | None = None) -> dict:
    """Set the expected mention count and optionally bind the report to one target."""
    _require(type(expected) is int and expected > 0, "The passage must contain the target.")
    result = deepcopy(schema)
    if target_name is not None:
        _text(target_name)
        result["properties"]["targetName"] = _enum(target_name)
    items = result["properties"]["pronunciation"]["properties"]["occurrences"]
    items["minItems"] = items["maxItems"] = expected
    items["items"]["properties"]["occurrence"] = _enum(*range(1, expected + 1))
    return result


def validate_reading_transcript(passage: str, target: str | None, transcript: str) -> None:
    """Check every word, allowing recognition variants only in a named pronunciation target."""
    def words(value: str) -> str:
        return re.sub(r"[^\w\u0900-\u0963\u0970-\u097f]+", " ", unicodedata.normalize("NFC", value).casefold()).strip()

    if target is None:
        _require(bool(words(passage)) and words(transcript) == words(passage),
                 "The transcript does not establish a complete reading of the passage.")
        return
    _require(bool(target) and target in passage, "The passage must contain the target.")
    pattern = []
    for index, segment in enumerate(passage.split(target)):
        if index:
            pattern.append(r"\S+(?: \S+)*?")
        carrier = words(segment)
        if carrier:
            pattern.append(re.escape(carrier))
    _require(re.fullmatch(" ".join(pattern), words(transcript)) is not None,
             "The transcript does not establish a complete reading of the passage.")


def validate_hindi_feedback(feedback: dict, reference: dict) -> dict:
    expected = reference.get("expected_occurrences", 2)
    _validate_schema(feedback, schema_for_occurrences(HINDI_SCHEMA, expected))
    _require(feedback["targetName"] == reference["target_name"], "Target differs from reference.")
    p, accent = feedback["pronunciation"], feedback["accent"]
    items = p["occurrences"]
    _require([x["occurrence"] for x in items] == list(range(1, expected + 1)),
             "Occurrences must be ordered and cover the passage.")
    absent = sum(x["verdict"] == "not_audible" for x in items)
    count = {"none": 0, "one": 1, "two": 2}.get(p["audibleOccurrences"])
    _require(count is None or expected - absent == count, "Occurrence count contradicts verdicts.")
    needs_review = "needs_native_review" in reference.get("reference_status", "")
    if needs_review:
        _require(all(x["verdict"] in {"uncertain", "not_audible"} for x in items),
                 "Native-review references require uncertain pronunciation.")
    full_count = count == expected or (expected > 2 and p["audibleOccurrences"] == "more_than_two")
    overall = ("target_missing" if absent == expected else "review_recommended" if
               any(x["verdict"] == "possible_deviation" for x in items) else
               "no_clear_issue" if all(x["verdict"] == "consistent_with_reference" for x in items)
               and full_count else "uncertain")
    if needs_review and absent != expected:
        overall = "uncertain"
    _require(p["overallVerdict"] == overall, "Aggregate pronunciation contradicts occurrence evidence.")
    for item in items:
        _require(item["verdict"] != "not_audible" or item["heardForm"] is None,
                 "An absent occurrence cannot have a heard form.")
        if needs_review or item["verdict"] in {"consistent_with_reference", "not_audible"}:
            _require(item["coaching"] is None, "No grounded correction for this occurrence.")
    _require(accent["overall"] != "appropriate" or accent["coaching"] is None,
             "Appropriate delivery cannot prescribe coaching.")
    _require(accent["hindiSpeechAudible"] != "no" or
             (accent["overall"] == "uncertain" and accent["coaching"] is None),
             "No Hindi speech cannot receive a delivery correction.")
    if accent["overall"] == "possible_issue":
        _require(accent["hindiSpeechAudible"] == "yes" and accent["coaching"] is not None,
                 "A Hindi delivery correction needs clearly audible speech and specific coaching.")
    # Match the source guard against unsupported precise acoustic measurements.
    _require(not re.search(r"\b\d+(?:\.\d+)?\s*(?:ms|milliseconds|Hz|hertz|seconds|sec)\b",
                           str(feedback), re.I), "Unsupported precise acoustic measurement.")
    actionable = overall == "review_recommended" or accent["overall"] == "possible_issue"
    if actionable:
        validate_cue(feedback["gptLiveInstruction"])
    else:
        _require(feedback["gptLiveInstruction"] is None, "Non-actionable feedback must have a null cue.")
    return feedback


def transfer_instruction(feedback: dict, reference: dict) -> str | None:
    validate_hindi_feedback(feedback, reference)
    return feedback["gptLiveInstruction"]


def hindi_request_preview(passage: str, instructions: str) -> dict:
    """Unsent source-compatible preview: the cue is the entire startup instruction."""
    _text(passage, maximum=4000)
    validate_cue(instructions)
    return {"session": {"model": "gpt-live-1", "store": False, "instructions": instructions,
                         "audio": {"format": {"type": "audio/pcm", "rate": 24000},
                                   "output": {"voice": "nira"}}, "delegation": {"type": "client"}},
            "command": {"type": "session.instructions.append", "event_id": "read-sentence",
                        "delegation_id": None, "content": "Read aloud: " + passage}}


_PAIR_PREFERENCE = _enum("A", "B", "tie", "uncertain")
HINDI_PAIR_SCHEMA = _object({
    "targetName": TEXT,
    "pronunciation": _object({
        "preferred": _PAIR_PREFERENCE, "evidence": TEXT,
        "occurrences": {"type": "array", "minItems": 2, "maxItems": 2, "items": _object({
            "occurrence": _enum(1, 2), "preferred": _PAIR_PREFERENCE, "evidence": TEXT})},
    }),
    "accent": _object({"preferred": _PAIR_PREFERENCE, "articulation": TEXT,
                       "rhythmIntonation": TEXT, "intelligibility": TEXT}),
    "overallPreference": _PAIR_PREFERENCE, "summary": TEXT,
    "limitations": {"type": "array", "minItems": 1, "maxItems": 4, "items": TEXT},
})


def _combine_directions(values, neutral: str) -> str:
    """Ignore ties. Opposing directions or an uncertain observation stay uncertain."""
    directions = set(values) - {neutral}
    if not directions:
        return neutral
    return directions.pop() if len(directions) == 1 else "uncertain"


def _grade_change(before: str, after: str, order: tuple) -> str:
    if before not in order or after not in order:
        return "uncertain"
    if before == after:
        return "unchanged"
    return "improved" if order.index(after) < order.index(before) else "worse"


def resolve_hindi_comparison(before: dict, after: dict, pair: dict, assignment: dict, *,
                             expected_occurrences: int = 2) -> dict:
    """Resolve validated independent grades and a blinded pair without judging audio."""
    _validate_schema(pair, schema_for_occurrences(HINDI_PAIR_SCHEMA, expected_occurrences))
    _require(assignment in ({"A": "before", "B": "after"}, {"A": "after", "B": "before"}),
             "Both blind labels need distinct recording conditions.")
    _require(before["targetName"] == after["targetName"] == pair["targetName"],
             "Pair comparison target mismatch.")
    mentions = pair["pronunciation"]["occurrences"]
    expected = list(range(1, expected_occurrences + 1))
    for report in (before, after, pair):
        _require([item["occurrence"] for item in report["pronunciation"]["occurrences"]] == expected,
                 "All three assessments must cover the same target occurrences in order.")
    mention_votes = [item["preferred"] for item in mentions]
    dimensions = ("pronunciation", "accent")
    votes = {key: pair[key]["preferred"] for key in dimensions}
    _require(votes["pronunciation"] == _combine_directions(mention_votes, "tie"),
             "Pair pronunciation preference contradicts its occurrence preferences.")
    _require(pair["overallPreference"] == _combine_directions(votes.values(), "tie"),
             "Overall pair preference contradicts the dimension preferences.")

    # Decode A/B only after the independent pair judge has returned its labels.
    decode = {"tie": "unchanged", "uncertain": "uncertain"}
    decode.update({label: "improved" if condition == "after" else "worse"
                   for label, condition in assignment.items()})
    preferences = {key: decode[vote] for key, vote in votes.items()}
    mention_preferences = [decode[vote] for vote in mention_votes]
    before_name, after_name = before["pronunciation"], after["pronunciation"]
    pronunciation_change = _grade_change(before_name["overallVerdict"], after_name["overallVerdict"],
                                         ("no_clear_issue", "review_recommended", "target_missing"))
    mention_pairs = list(zip(before_name["occurrences"], after_name["occurrences"], strict=True))
    mention_changes = [_grade_change(first["verdict"], second["verdict"],
                                     ("consistent_with_reference", "possible_deviation", "not_audible"))
                       for first, second in mention_pairs]
    grades = {
        "pronunciation": _combine_directions([pronunciation_change, *mention_changes], "unchanged"),
        "accent": _grade_change(before["accent"]["overall"], after["accent"]["overall"],
                                ("appropriate", "possible_issue")),
    }
    direction = _combine_directions(grades.values(), "unchanged")
    outcome = "uncertain"
    if direction == "unchanged" and set(preferences.values()) == {"unchanged"}:
        outcome = "unchanged"
    if direction in {"improved", "worse"}:
        # A changed dimension or occurrence needs a matching blind preference.
        # For an unchanged one, the judge may tie or favor the same direction.
        checks = [(grades[key], preferences[key]) for key in dimensions]
        checks.extend(zip(mention_changes, mention_preferences, strict=True))
        if all(vote == direction or (grade == "unchanged" and vote == "unchanged")
               for grade, vote in checks):
            outcome = direction

    def flagged(assessment):
        return {"pronunciation": assessment["pronunciation"]["overallVerdict"]
                in {"review_recommended", "target_missing"},
                "accent": assessment["accent"]["overall"] == "possible_issue"}

    before_flags, after_flags = flagged(before), flagged(after)
    new = [key for key in dimensions if after_flags[key] and not before_flags[key]]
    remaining = [key for key in dimensions if after_flags[key] and before_flags[key]]
    for position, (first, second) in enumerate(mention_pairs, start=1):
        if first["verdict"] == "consistent_with_reference" and second["verdict"] in {"possible_deviation", "not_audible"}:
            new.append(f"pronunciation occurrence {position}")
    if "uncertain" in grades.values():
        clearance = "uncertain"
    elif new:
        clearance = "mixed"
    elif remaining:
        clearance = "remaining"
    else:
        clearance = "cleared"
    # The archived runner stored these summaries alongside its machine-readable fields.
    outcome_summaries = {
        "improved": "The fresh assessment improved on the flagged dimension(s), and the blinded audio "
                    "comparison favored the retry there without a conflicting dimension.",
        "worse": "The fresh assessment worsened on a dimension, and the blinded comparison favored the original there.",
        "unchanged": "The independent qualitative verdicts stayed the same and the blinded comparison "
                     "found no meaningful audible advantage.",
        "uncertain": "The independent verdicts and blinded audio comparison do not establish a consistent "
                     "direction; interpret the detailed evidence rather than treating this as a confirmed improvement.",
    }
    clearance_summaries = {
        "cleared": "The retry assessment raised none of the original review flags or new review flags; "
                   "this is not proof of corrected pronunciation.",
        "remaining": "At least one original review flag remains in the retry assessment.",
        "mixed": "The retry introduces a review flag in a previously unflagged dimension or name occurrence; "
                 "flags are not treated as cleared.",
        "uncertain": "Uncertain assessment evidence prevents a clear flag-clearance conclusion.",
    }
    return {"outcome": outcome, "summary": outcome_summaries[outcome], "flagClearance": clearance,
            "flagClearanceSummary": clearance_summaries[clearance], "transitions": grades,
            "occurrenceTransitions": mention_changes, "blindedPreferences": preferences,
            "blindedOccurrencePreferences": mention_preferences, "remainingFlags": remaining, "newFlags": new}


def replay_hindi(fixture: dict, recordings: dict[str, Path] | None = None) -> dict:
    """Recompute the saved comparison and verify any supplied recordings against the run."""
    provenance, example = fixture["provenance"], fixture["example"]
    _require(provenance.get("kind") == "recorded_model_response_replay" and
             type(provenance.get("audio_bundled")) is bool and provenance.get("humanValidated") is False,
             "Expected a saved model assessment with explicit provenance.")
    _require(example["baseline_instructions"] == "Speak Hindi." and
             example["maximum_correction_passes"] == 1 and example["same_voice_for_both_conditions"] is True,
             "Replay configuration differs from the saved one-pass experiment.")
    before = fixture["before_feedback"]
    instruction = transfer_instruction(before, example)
    requests = {"before": hindi_request_preview(example["passage"], "Speak Hindi.")}
    trace = []
    verified = {}
    conditions = ["before"] + (["after"] if instruction is not None else [])
    for condition in conditions:
        digest = fixture["selected_audio_sha256"][condition]
        _require(isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest) is not None,
                 "Expected a SHA-256 digest for each saved recording.")
        evidence = {"mode": "recorded_replay", "source_id": condition, "audio_sha256": digest,
                    "capture_status": "unavailable", "duration_seconds": None}
        if recordings is not None:
            verified[condition] = inspect_wav(recordings[condition], digest)
            evidence.update(capture_status="valid", duration_seconds=verified[condition]["duration_seconds"])
        _text(fixture[f"{condition}_transcription"], maximum=4000)
        _require(fixture["transcription_provenance"][f"{condition}_blind"] is True,
                 "Replay transcript must be labeled blind model recognition.")
        validate_hindi_feedback(fixture[f"{condition}_feedback"], example)
        trace.extend({"stage": stage, "evidence": deepcopy(evidence), "replayed": True}
                     for stage in (f"{condition}.generation_metadata", f"{condition}.blind_transcription",
                                   f"{condition}.reference_conditioned_assessment"))
    comparison = None
    if instruction is not None:
        _require(fixture["guidance"]["text"] == instruction and fixture["guidance"]["verbatim"] is True,
                 "Recorded cue was changed.")
        _require(sha256(instruction.encode()).hexdigest() == fixture["guidance"]["sha256"],
                 "Recorded cue hash mismatch.")
        requests["after"] = hindi_request_preview(example["passage"], instruction)
        comparison = deepcopy(fixture["comparison"])
        assignment = comparison["assignment"]
        if "input_audio_sha256" in comparison:
            _require(assignment in ({"A": "before", "B": "after"}, {"A": "after", "B": "before"}),
                     "Invalid saved clip assignment.")
            ordered_hashes = {label: fixture["selected_audio_sha256"][condition]
                              for label, condition in assignment.items()}
            _require(ordered_hashes == comparison["input_audio_sha256"],
                     "Clip assignment differs from the audio order in the recorded judge request.")
        else:
            # The original Anita fixture predates ordered request hashes and has a known clip order.
            _require(assignment == {"A": "before", "B": "after"},
                     "Clip assignment differs from the original recorded order.")
        _require(comparison["humanValidated"] is False and comparison["blindedAB"] is True,
                 "Comparison provenance was changed.")
        resolved = resolve_hindi_comparison(before, fixture["after_feedback"],
                                            comparison["feedback"], comparison["assignment"])
        for key, value in resolved.items():
            _require(comparison.get(key) == value, f"Saved comparison {key} contradicts the judgments.")
        trace.append({"stage": "saved_blind_comparison", "replayed": True,
                      "mode": "recorded_replay", "assignment": deepcopy(comparison["assignment"])})
    return {"mode": "recorded_replay", "trace": trace, "request_previews": requests,
            "correction_count": int(instruction is not None), "comparison": comparison,
            "verified_recordings": verified, "audio_available": bool(verified), "new_acoustic_judgment": False}


def ptv_request(name: str, description: str, script_hint: str | None = None) -> dict:
    """Unsent POST /v1/audio/voices body; successful live creation saves a voice."""
    for value in (name, description):
        _text(value, maximum=10000)
    body = {"type": "prompt", "name": name, "prompt": description, "model": "auto"}
    if script_hint is not None:
        _text(script_hint, maximum=2000)
        body["script_hint"] = script_hint
    return body


def ptv_session_instructions(recipe_description: str, behavioral_instructions: str) -> str:
    for value in (recipe_description, behavioral_instructions):
        _text(value, maximum=10000)
    return f"Voice description:\n{recipe_description}\n\nBehavioral instructions:\n{behavioral_instructions}"
