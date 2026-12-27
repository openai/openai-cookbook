"""Run the verification example through CRAWL's offline protocol fixtures."""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from assistants.config import ASSISTANT_ENV_DEFAULTS
from assistants.examples.verification.checks import fixture_failures
from assistants.examples.verification.resources import (
    SCENARIOS_PATH,
    load_scenarios,
    resources_for_scenario,
)
from crawl_harness.evaluate import (
    build_error_info,
    build_failed_result,
    load_system_prompt,
    load_tools,
    run_single_eval,
)
from shared.artifacts import create_run_directory
from shared.paths import require_external_output
from shared.reporting.results import build_results_report, ensure_dir, write_json
from shared.single_turn.types import CrawlEvalRunConfig, SingleTurnEvalResult


def _load_example_tools(path: Path) -> list[dict[str, Any]]:
    """The offline transport can replay a call even if its advertised schema is wrong."""
    tools = load_tools(path)
    arguments = {"verify_date_of_birth": "date_of_birth", "transfer_to_human": "reason"}
    if {tool["name"] for tool in tools} != arguments.keys():
        raise ValueError("The example requires exactly verify_date_of_birth and transfer_to_human")
    for tool in tools:
        argument = arguments[tool["name"]]
        match tool:
            case {
                "strict": True,
                "parameters": {
                    "type": "object",
                    "properties": dict(properties),
                    "required": [required],
                    "additionalProperties": False,
                },
            } if required == argument and set(properties) == {argument}:
                if isinstance(properties[argument], dict) and properties[argument].get("type") == "string":
                    continue
        raise ValueError(f"{tool['name']} must require exactly one string argument named {argument}")
    return tools


async def run_examples(out: Path, *, scenario_id: str | None = None) -> list[SingleTurnEvalResult]:
    """Save native reports for explicit offline scripts; never instantiate API clients."""
    scenarios = load_scenarios()
    if scenario_id is not None:
        scenarios = [scenario for scenario in scenarios if scenario.id == scenario_id]
    if not scenarios:
        if scenario_id is not None:
            raise ValueError(f"Unknown verification scenario: {scenario_id}")
        raise ValueError("The verification dataset contains no scenarios")

    # Prompts, definitions and policy are shared. Each executor gets its own private record.
    cases = [(scenario, resources_for_scenario(scenario.id)) for scenario in scenarios]
    _, shared = cases[0]
    tools = _load_example_tools(shared.tools_file)
    facts = shared.load_facts()
    system_prompt = load_system_prompt(shared.system_prompt_file)
    backend_system_prompt = load_system_prompt(shared.backend_system_prompt_file)
    out = require_external_output(out)
    out = create_run_directory(out.parent, out.name)
    audio_dir, events_dir, transcripts_dir = (ensure_dir(out / name) for name in ("audio", "events", "transcripts"))
    config = CrawlEvalRunConfig(
        run_name=out.name,
        model=ASSISTANT_ENV_DEFAULTS["OPENAI_LIVE_MODEL"],
        backend_model=ASSISTANT_ENV_DEFAULTS["OPENAI_LIVE_BACKEND_MODEL"],
        endpoint="https://unused.invalid/v1/live/sessions",
        response_timeout_seconds=15,
        tts_model="unused-offline",
        voice=ASSISTANT_ENV_DEFAULTS["OPENAI_LIVE_VOICE"],
        chunk_ms=20,
        sample_rate_hz=24_000,
        input_audio_format="pcm16",
        output_audio_format="pcm16",
        real_time=False,
        data=SCENARIOS_PATH,
        system_prompt_file=shared.system_prompt_file,
        backend_system_prompt_file=shared.backend_system_prompt_file,
        tools_file=shared.tools_file,
        facts_file=shared.facts_file,
        offline=True,
    )
    results = []
    for scenario, resources in cases:
        try:
            result = await run_single_eval(
                tts_client=None,
                judge_client=None,
                scenario=scenario,
                system_prompt=system_prompt,
                backend_system_prompt=backend_system_prompt,
                tools=tools,
                resources=resources,
                business_facts=facts,
                config=config,
                run_audio_dir=audio_dir,
                run_events_dir=events_dir,
                run_transcript_dir=transcripts_dir,
            )
        except Exception as exc:
            # Preserve the failed scenario in the native report and continue the batch, as CRAWL does.
            error = build_error_info(exc, "example_execution")
            result = build_failed_result(scenario, audio_dir, events_dir, transcripts_dir, error)
        results.append(result)
    report = build_results_report(
        module="crawl",
        run_name=out.name,
        execution_mode="offline_fixture",
        interaction="single_turn",
        dataset=SCENARIOS_PATH,
        configuration={"application": "verification", "audio_source": "synthetic_tone", "assistant_mode": "responses"},
        rows=[result.to_result_row() for result in results],
        run_dir=out,
        scenario_id_key="example_id",
    )
    write_json(out / "results.json", report)
    return results


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="Use a new directory to preserve previous runs.")
    parser.add_argument("--scenario", help="Run one scenario by ID, such as dob_mismatch.")
    args = parser.parse_args(argv)
    try:
        results = asyncio.run(run_examples(args.out, scenario_id=args.scenario))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))

    passed = sum(result.assessment.get("passed") is True for result in results)
    print(f"Native CRAWL assessments: {passed}/{len(results)} passed.")
    failed = False
    for result in results:
        failures = fixture_failures(result)
        if failures:
            failed = True
            print(f"{result.example_id}: {', '.join(failures)}")
    print(f"Scripted fixture checks: {'failed' if failed else 'passed'}. Semantic judgment was not run.")
    print(f"Results: {args.out.expanduser().resolve() / 'results.json'}")
    return int(failed or passed != len(results))


if __name__ == "__main__":
    raise SystemExit(main())
