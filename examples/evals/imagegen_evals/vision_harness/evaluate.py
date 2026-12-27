from __future__ import annotations

from typing import Any

from .graders import Grader
from .runners import ImageEditRunner, ImageGenerationRunner, validate_image_count
from .storage import OutputStore
from .types import ModelResponse, ModelRun, Score, TestCase


def _as_score_list(score_or_scores: Score | list[Score]) -> list[Score]:
    if isinstance(score_or_scores, list):
        return score_or_scores
    return [score_or_scores]


def evaluate(
    *,
    cases: list[TestCase],
    model_runs: list[ModelRun],
    graders: list[Grader],
    output_store: OutputStore,
) -> list[dict[str, Any]]:
    # A bad count late in a sweep should fail before the first paid request.
    selected_tasks = {case.task_type for case in cases}
    for run_cfg in model_runs:
        if run_cfg.task_type in selected_tasks:
            validate_image_count(run_cfg.params)

    gen_runner = ImageGenerationRunner()
    edit_runner = ImageEditRunner()

    results: list[dict[str, Any]] = []

    for case in cases:
        for run_cfg in model_runs:
            if run_cfg.task_type != case.task_type:
                continue

            if case.task_type == "image_generation":
                response = gen_runner.run(case, run_cfg, output_store)
            elif case.task_type == "image_editing":
                response = edit_runner.run(case, run_cfg, output_store)
            else:
                raise ValueError(f"Unknown task_type: {case.task_type}")

            if not response.artifacts:
                raise ValueError(f"No image returned for {case.id}.")
            for artifact in response.artifacts:
                candidate = ModelResponse(artifacts=[artifact], raw=response.raw)
                score_map: dict[str, Any] = {}
                reason_map: dict[str, str] = {}

                for grader in graders:
                    scored = grader.grade(candidate, case)
                    for score in _as_score_list(scored):
                        if score.key in score_map:
                            raise ValueError(f"Duplicate score key: {score.key}")
                        score_map[score.key] = score.value
                        reason_map[score.key] = score.reason

                results.append(
                    {
                        "test_id": case.id,
                        "model_label": run_cfg.label,
                        "judge_models": [
                            grader.judge_model
                            for grader in graders
                            if hasattr(grader, "judge_model")
                        ],
                        "task_type": case.task_type,
                        "artifact_paths": [str(artifact.path)],
                        "scores": score_map,
                        "reasons": reason_map,
                        "run_params": run_cfg.params,
                    }
                )

    return results
