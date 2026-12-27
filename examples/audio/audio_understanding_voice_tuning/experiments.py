"""Optional conversation experiments. Only explicitly called stages spend API credits."""

import json
from pathlib import Path

import conversation_eval as evaluation
import prompt_tuning as tuning
from comparison import voice_prompt_matrix
from voice_tuning import prompt, read_fixture

SPLITS = ("development", "heldout", "stress")


def grading_settings(evaluator):
    """Use identical instructions when grading recordings and reading saved scores."""
    if not evaluator.strip():
        raise ValueError("Select an audio evaluator.")
    rubric = read_fixture("rubric_template.json")
    rubric.update(
        version=evaluation.RUBRIC_VERSION,
        criterion_anchors={**evaluation.CHECK_ANCHORS, **evaluation.QUALITY_ANCHORS},
    )
    rubric.update(read_fixture("evaluation_profile.json"))
    instructions = prompt("conversation_judge.md") + "\n\n## Application rubric\n"
    return {
        "model": evaluator,
        "rubric": rubric,
        "instructions": instructions + json.dumps(rubric, ensure_ascii=False, indent=2),
    }


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def review_capture(folder, *, model, evaluator, destination):
    """Grade a reviewed conversation, then ask for proposed edits without applying them."""
    folder = Path(folder)
    capture = read_json(folder / "run.json")
    if (
        capture["status"] != "captured_requires_review"
        or not capture["turns"]
        or any(turn.get("review") != "complete" for turn in capture["turns"])
    ):
        raise ValueError(
            "Listen to all recorded windows and mark complete turns before tuning."
        )
    config = capture["config"]
    if config["model"] != model:
        raise ValueError(
            "The saved capture uses a different Live model. Match it or record a new baseline."
        )
    custom = config["voice_id"].startswith("voice_")
    description = config.get("prompt_to_voice_prompt")
    if custom != bool(description and description.strip()):
        raise ValueError(
            "Supply the exact creation description for custom voices only."
        )
    behavior = config.get("behavior_system_prompt")
    if not behavior or config["system_prompt"] != behavior + (
        "\n\nVoice description:\n" + description if custom else ""
    ):
        raise ValueError(
            "Restore the exact behavioral and runtime prompts before tuning."
        )
    hint = config.get("prompt_to_voice_script_hint") if custom else None
    source = {
        "key": "source-baseline-voice",
        "voice_id": config["voice_id"],
        "kind": "custom" if custom else "stock",
        "creation_description": description,
        "script_hint": hint,
        "script_hint_status": "recorded"
        if hint
        else config.get(
            "script_hint_status", "unknown" if custom else "not_applicable"
        ),
        "creation_parameters": config.get("voice_creation_parameters"),
    }
    recipe = read_fixture("dual_prompt_recipe.json")
    recipe.update(model=model, system_prompt_v0=behavior)
    if custom:
        recipe["voice_description_v0"] = description
    # Reserve a new folder before the first paid call. Keep local provenance out of the request.
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    assessment = evaluation.grade_conversation(folder, **grading_settings(evaluator))
    proposal = tuning.propose_prompt_edits(
        assessment, recipe, model=evaluator, destination=destination / "proposal"
    )
    recipe.update(
        source_voice_record=source,
        source_capture=str(folder),
        source_configuration_sha256=evaluation.digest(config),
    )
    evaluation.write_json(destination / "baseline.json", recipe)
    return recipe, assessment, proposal


def matrix(recipe, *, candidates=(), stock="marin"):
    """Plan a matched comparison. Keep the exact original voice as a control."""
    prompts = tuning.expanded_prompts(recipe)
    voices = [{"key": "stock", "kind": "stock", "voice_id": stock}]
    if recipe["voice_description_delta_v1"].strip():
        if len(candidates) != 2 or any(
            voice["kind"] != "custom"
            or voice["creation_description"] != prompts[key]
            or voice["script_hint"] != prompts["script_hint"]
            for voice, key in zip(candidates, ("voice_v0", "voice_v1"), strict=True)
        ):
            raise ValueError(
                "Supply the two saved voices with matching descriptions and creation hint."
            )
        voices.extend(candidates)
    elif candidates:
        raise ValueError("Reuse the existing voice for a system-only change.")
    source = recipe.get("source_voice_record", voices[0])
    if source["voice_id"] != stock:
        voices.append(source)
    if len({v["voice_id"] for v in voices}) != len(voices):
        raise ValueError("Use distinct voice IDs for each draw.")
    policies = [{"key": "baseline", "system_prompt": prompts["system_v0"]}]
    if recipe["system_prompt_delta_v1"].strip():
        policies.append({"key": "revised", "system_prompt": prompts["system_v1"]})
    configs = voice_prompt_matrix(voices, policies, model=recipe["model"])
    if not all(c["configured"] for c in configs):
        raise ValueError("Configure every voice before running the matrix.")
    baseline = next(
        c["version"] for c in configs if c["voice_id"] == source["voice_id"]
    )
    return configs, baseline


def conversation_suite():
    short = read_fixture("conversation_suite.json")
    long = read_fixture("long_conversation_suite.json")
    return {
        "schema_version": 1,
        "name": "Matched short, held-out and long-call matrix",
        "cases": short["cases"] + long["cases"],
    }


def _experiment(folder, configs, suite):
    saved = read_json(folder / "experiment.json")
    if (
        saved["configs"] != configs
        or saved["suite_sha256"] != evaluation.digest(suite)
        or saved["suite"] != suite
        or saved["split"] != folder.name
    ):
        raise ValueError(
            "Restore the original configurations, split and suite for this experiment."
        )
    return saved


def capture_split(root, configs, suite, callers, *, split, repeats=2):
    """Record only the named split. Never implicitly advance to validation."""
    if split not in SPLITS:
        raise ValueError("Select development, heldout or stress.")
    root = Path(root)
    for name in SPLITS:
        if (root / name).exists():
            if name == split:
                raise FileExistsError(
                    f"Keep the previous {name} recordings. Use a new experiment."
                )
            _experiment(root / name, configs, suite)
    return evaluation.benchmark(
        configs, suite, callers, root / split, split=split, repeats=repeats
    )


def reopen(root, configs, suite, *, split):
    """Read an existing schedule offline. Ignore stray folders and incomplete captures."""
    if split not in SPLITS:
        raise ValueError("Select development, heldout or stress.")
    folder = Path(root) / split
    saved = _experiment(folder, configs, suite)
    cases = {case["id"]: case for case in suite["cases"] if case["split"] == split}
    paths = []
    seen = set()
    for job in saved["schedule"]:
        index, case, repeat = job["config_index"], job["case_id"], job["repeat"]
        path = folder / f"config-{index}" / f"{case}-repeat-{repeat}"
        if (
            case not in cases
            or not 0 <= index < len(configs)
            or path in seen
            or not 0 <= repeat < saved["repeats"]
            or not path.resolve().is_relative_to(folder.resolve())
        ):
            raise ValueError("Invalid or duplicate scheduled capture.")
        seen.add(path)
        if not (path / "run.json").is_file():
            continue
        record = read_json(path / "run.json")
        if record["config"] != configs[index] or record["case"] != cases[case]:
            raise ValueError(
                "Capture differs from its scheduled case or configuration."
            )
        if record["status"] == "captured_requires_review":
            paths.append(path)
    return paths


def initialize_decision(path, template):
    """Never overwrite a human decision when reopening recordings."""
    path = Path(path)
    try:
        with path.open("x", encoding="utf-8") as handle:
            json.dump(template, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    except FileExistsError:
        return read_json(path), "existing"
    return template, "new"
