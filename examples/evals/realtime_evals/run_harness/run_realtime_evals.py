"""Realtime eval run harness runner.

Model-simulated multi-turn harness that uses a realtime model as the user
(simulator) and another realtime model as the assistant under test. It streams
simulator audio into the assistant with fixed chunking, mocks tools
deterministically, and records full traces.

Results:
  run_harness/results/<run_id>/results.csv
  run_harness/results/<run_id>/summary.json
  run_harness/results/<run_id>/events/<simulation_id>.jsonl
"""

import argparse
import asyncio
import concurrent.futures
import json
import sys
from contextlib import AsyncExitStack
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, cast

import pandas as pd
from openai import AsyncOpenAI, OpenAI
from openai.types.realtime import RealtimeSessionCreateRequestParam
from tqdm import tqdm

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared.graders import (
    DEFAULT_GRADER_MODEL,
    compute_tool_call_grade,
    run_json_schema_grader,
)
from shared.metrics_utils import add_grade_means, add_numeric_summaries, order_columns
from shared.realtime_harness_utils import (
    DEFAULT_REALTIME_MODEL,
    RealtimeResponseError,
    audio_format_config,
    collect_realtime_response,
    create_run_dir,
    ensure_dir,
    load_cases,
    render_run_plots,
    stream_audio_to_connection,
    write_pcm16_wav,
)
from shared.result_types import (
    EvalErrorInfo,
    ExpectedToolCall,
    OutputTokenUsage,
    ResultLatencies,
    RunEvalRunConfig,
    RunEvalRunSummary,
    RunSimulationResult,
    RunTurnArtifactPaths,
    RunTurnResult,
    ToolCallGrade,
    ToolCallRecord,
    ToolOutputRecord,
)

DEFAULT_DATA_CSV = ROOT_DIR / "run_harness" / "data" / "simulations.csv"
DEFAULT_RESULTS_DIR = ROOT_DIR / "run_harness" / "results"
DEFAULT_ASSISTANT_MODEL = DEFAULT_REALTIME_MODEL
DEFAULT_SIMULATOR_MODEL = DEFAULT_REALTIME_MODEL
DEFAULT_JUDGE_MODEL = DEFAULT_GRADER_MODEL
DEFAULT_CHUNK_MS = 20
DEFAULT_SAMPLE_RATE_HZ = 24000
DEFAULT_INPUT_AUDIO_FORMAT = "pcm16"
DEFAULT_OUTPUT_AUDIO_FORMAT = "pcm16"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        allow_abbrev=False,
        description="Run realtime multi-turn evals with a user simulator.",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        required=True,
        help="Allow paid API calls. Use only synthetic or authorized inputs.",
    )
    parser.add_argument("--data-csv", type=Path, default=DEFAULT_DATA_CSV)
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS_DIR)
    parser.add_argument("--run-name", type=str, default="")
    parser.add_argument("--model", type=str, default="")
    parser.add_argument("--assistant-model", type=str, default="")
    parser.add_argument("--simulator-model", type=str, default="")
    parser.add_argument("--system-prompt-file", type=Path, default=None)
    parser.add_argument("--tools-file", type=Path, default=None)
    parser.add_argument("--assistant-system-prompt-file", type=Path, default=None)
    parser.add_argument("--assistant-tools-file", type=Path, default=None)
    parser.add_argument("--simulator-system-prompt", type=str, default="")
    parser.add_argument("--chunk-ms", type=int, default=DEFAULT_CHUNK_MS)
    parser.add_argument("--sample-rate-hz", type=int, default=DEFAULT_SAMPLE_RATE_HZ)
    parser.add_argument(
        "--input-audio-format", type=str, default=DEFAULT_INPUT_AUDIO_FORMAT
    )
    parser.add_argument(
        "--output-audio-format", type=str, default=DEFAULT_OUTPUT_AUDIO_FORMAT
    )
    parser.add_argument(
        "--real-time", action="store_true", help="Send audio at real-time cadence."
    )
    parser.add_argument(
        "--max-turns",
        type=int,
        default=0,
        help="Cap each simulation at this many turns. Zero keeps the configured limit.",
    )
    parser.add_argument("--max-examples", type=int, default=0)
    parser.add_argument("--judge-model", type=str, default=DEFAULT_JUDGE_MODEL)
    parser.add_argument(
        "--skip-plots",
        action="store_true",
        help="Skip rendering styled summary plots into results/<run_id>/plots/.",
    )
    args = parser.parse_args()
    if args.max_turns < 0:
        parser.error("--max-turns must be nonnegative.")
    if (
        args.input_audio_format != DEFAULT_INPUT_AUDIO_FORMAT
        or args.output_audio_format != DEFAULT_OUTPUT_AUDIO_FORMAT
        or args.sample_rate_hz != DEFAULT_SAMPLE_RATE_HZ
    ):
        parser.error("Simulation audio requires 24 kHz PCM16 in both directions.")
    if args.chunk_ms <= 0:
        parser.error("--chunk-ms must be positive.")
    if args.max_examples < 0:
        parser.error("--max-examples must be nonnegative.")
    return args


def resolve_path(path_value: str, base_dir: Path) -> Path:
    if not path_value:
        raise ValueError("Path value is empty")
    candidate = Path(path_value)
    if not candidate.is_absolute():
        candidate = base_dir / candidate
    return candidate


def load_system_prompt(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def load_tools(path: Path) -> List[Dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_simulation_index(path: Path) -> pd.DataFrame:
    cases = load_cases(path, "simulation_id", {"simulation_path"})
    if "max_turns_override" in cases:
        # Older CSVs with blank overrides can contain whole numbers like 2.0.
        raw = cases["max_turns_override"].str.strip().replace("", "0")
        if not raw.str.fullmatch(r"[0-9]+(?:\.0+)?").all():
            raise ValueError(
                "max_turns_override must be a nonnegative integer or blank."
            )
        cases["max_turns_override"] = raw.str.replace(r"\.0+$", "", regex=True).map(int)
    return cases


def _prepare_graders(graders: object, path: Path, *, require_ids: bool) -> None:
    """Resolve runner defaults and check the keys shared by all grades on a turn."""
    if not isinstance(graders, dict):
        raise ValueError(f"`graders` in {path} must be an object.")

    # Trace grades share the last turn's score and rationale columns.
    seen: dict[str, str] = {}
    for level, judge_id in (
        ("turn_level", "turn_grader"),
        ("trace_level", "trace_grader"),
    ):
        entries = graders.get(level, [])
        if not isinstance(entries, list):
            raise ValueError(f"`graders.{level}` in {path} must be a list.")
        for index, grader in enumerate(entries, start=1):
            field = f"graders.{level}[{index}]"
            if not isinstance(grader, dict):
                raise ValueError(f"`{field}` in {path} must be an object.")
            if "id" not in grader and not require_ids:
                kind = grader_type(grader)
                if kind == "llm_as_judge":
                    grader["id"] = judge_id
                elif level == "turn_level" and kind in ("tool_call", "tool_call_args"):
                    grader["id"] = kind
                else:
                    continue  # The runner skips unsupported grader types.

            grader_id = grader.get("id")
            if not isinstance(grader_id, str) or not grader_id.strip():
                raise ValueError(f"`{field}.id` in {path} must be a non-empty string.")
            if grader_id in seen:
                raise ValueError(
                    f"Duplicate grader ID {grader_id!r} in {path}. "
                    f"`{seen[grader_id]}` and `{field}` must use different IDs."
                )
            seen[grader_id] = field


def load_simulation(
    path: Path, expected_id: str | None = None, *, require_grader_ids: bool = False
) -> Dict[str, Any]:
    """Validate the scenario before offline checks or a paid simulation."""
    source = path.read_text(encoding="utf-8")
    simulation = json.loads(source)
    if not isinstance(simulation, dict):
        raise ValueError(f"Simulation file must contain an object: {path}")
    if (
        expected_id is not None
        and simulation.get("simulation_id", expected_id) != expected_id
    ):
        raise ValueError(
            f"`simulation_id` mismatch in {path}. Use the exact CSV ID as a string."
        )

    audio = simulation.get("audio", {})
    if not isinstance(audio, dict):
        raise ValueError(f"`audio` must be an object in {path}.")
    if (
        audio.get("input_format", DEFAULT_INPUT_AUDIO_FORMAT)
        != DEFAULT_INPUT_AUDIO_FORMAT
        or audio.get("output_format", DEFAULT_OUTPUT_AUDIO_FORMAT)
        != DEFAULT_OUTPUT_AUDIO_FORMAT
        or audio.get("sample_rate_hz", DEFAULT_SAMPLE_RATE_HZ) != DEFAULT_SAMPLE_RATE_HZ
    ):
        raise ValueError("Simulation audio requires 24 kHz PCM16 in both directions.")
    chunk = audio.get("chunk_ms", DEFAULT_CHUNK_MS)
    if type(chunk) is not int or chunk <= 0:
        raise ValueError("chunk_ms must be a positive integer.")
    if not isinstance(audio.get("real_time", False), bool):
        raise ValueError("real_time must be a boolean.")
    _prepare_graders(
        simulation.get("graders", {}), path, require_ids=require_grader_ids
    )
    # Only expectations need exact decimals. Keep ordinary floats in the
    # session settings and mock outputs sent to the SDK.
    if "expected_tool_call" in simulation:
        simulation["expected_tool_call"] = json.loads(source, parse_float=Decimal)[
            "expected_tool_call"
        ]
    return simulation


def _expected_args_json(value: Any) -> str:
    """Emit decimal literals as JSON numbers, retaining the type used for grading."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        fields = [
            f"{json.dumps(k)}: {_expected_args_json(v)}" for k, v in value.items()
        ]
        return "{" + ", ".join(fields) + "}"
    if isinstance(value, list):
        return "[" + ", ".join([_expected_args_json(item) for item in value]) + "]"
    return json.dumps(value)


def build_error_info(exc: Exception, default_stage: str) -> EvalErrorInfo:
    failure_stage = default_stage
    if isinstance(exc, RealtimeResponseError) and exc.failure_stage:
        failure_stage = exc.failure_stage
    return EvalErrorInfo(
        status="failed",
        failure_stage=failure_stage,
        error_type=type(exc).__name__,
        error_message=str(exc),
    )


def build_failed_turn(
    run_dir: Path,
    simulation_id: str,
    turn_index: int,
    assistant_model: str,
    simulator_model: str,
    error_info: EvalErrorInfo,
) -> RunTurnResult:
    run_audio_dir = run_dir / "audio" / simulation_id
    trace_path = run_dir / "events" / f"{simulation_id}.jsonl"
    return RunTurnResult(
        simulation_id=simulation_id,
        assistant_model=assistant_model,
        simulator_model=simulator_model,
        turn_index=turn_index,
        user_text="",
        assistant_text="",
        expected_tool_call=ExpectedToolCall(),
        tool_calls=[],
        tool_outputs=[],
        tool_call_grade=ToolCallGrade(),
        artifact_paths=RunTurnArtifactPaths(
            user_audio_path=run_audio_dir / f"turn_{turn_index:02d}_user.wav",
            assistant_audio_path=run_audio_dir / f"turn_{turn_index:02d}_assistant.wav",
            event_log_path=trace_path,
        ),
        latencies=ResultLatencies(),
        output_tokens=OutputTokenUsage(),
        error_info=error_info,
    )


def build_failed_simulation_result(
    simulation_row: pd.Series,
    args: argparse.Namespace,
    run_dir: Path,
    error_info: EvalErrorInfo,
) -> RunSimulationResult:
    simulation_id = str(simulation_row.get("simulation_id", "")).strip() or "unknown"
    # Turn zero is reserved for failures before any turn starts.
    row = build_failed_turn(
        run_dir,
        simulation_id,
        0,
        args.assistant_model or args.model or "",
        args.simulator_model or "",
        error_info,
    )
    return RunSimulationResult(
        rows=[row],
        turn_grade_requests=[],
        trace_grade_requests=[],
        simulation_id=simulation_id,
    )


def compute_tool_outputs(
    tool_calls: List[ToolCallRecord], tool_mocks: Dict[str, Dict[str, Any]]
) -> List[ToolOutputRecord]:
    outputs: List[ToolOutputRecord] = []
    for call in tool_calls:
        tool_name = call.name
        output = tool_mocks.get(tool_name, {"status": "Unsupported tool"})
        outputs.append(ToolOutputRecord.from_tool_call(call, output))
    return outputs


def build_tool_output_by_call_id(
    tool_outputs: List[ToolOutputRecord],
) -> Dict[str, ToolOutputRecord]:
    outputs_by_call_id: Dict[str, ToolOutputRecord] = {}
    for output in tool_outputs:
        call_id = output.call_id
        if not call_id:
            continue
        outputs_by_call_id[call_id] = output
    return outputs_by_call_id


def transcript_lines_for_assistant_turn(
    turn_index: int,
    response_segments: List[Dict[str, Any]],
    tool_outputs_by_call_id: Dict[str, ToolOutputRecord],
) -> List[str]:
    lines: List[str] = []
    for segment in response_segments:
        assistant_text = str(segment.get("assistant_text", "")).strip()
        if assistant_text:
            lines.append(f"TURN {turn_index} ASSISTANT: {assistant_text}")
        for tool_call in segment.get("tool_calls", []):
            lines.append(f"TURN {turn_index} TOOL_CALL: {json.dumps(tool_call)}")
            call_id = str(tool_call.get("call_id", "")).strip()
            if call_id and call_id in tool_outputs_by_call_id:
                lines.append(
                    f"TURN {turn_index} TOOL_OUTPUT: "
                    f"{json.dumps(tool_outputs_by_call_id[call_id].to_dict())}"
                )
    return lines


def build_simulator_prompt_text(
    history: List[Dict[str, str]], fixed_first_turn: str, turn_index: int
) -> str:
    if turn_index == 1:
        return f"Repeat exactly the following user utterance:\n{fixed_first_turn}"

    lines = ["Conversation so far:"]
    for message in history:
        role = message["role"].capitalize()
        lines.append(f"{role}: {message['text']}")
    lines.append("Next user response:")
    return "\n".join(lines)


def build_turn_context(
    simulation_id: str,
    scenario: str,
    turn_index: int,
    user_text: str,
    assistant_text: str,
    tool_calls: List[ToolCallRecord],
    tool_outputs: List[ToolOutputRecord],
) -> str:
    return (
        f"Simulation: {simulation_id}\n"
        f"Scenario: {scenario}\n"
        f"Turn: {turn_index}\n"
        f"User: {user_text}\n"
        f"Assistant: {assistant_text}\n"
        f"Tool Calls: {json.dumps([tool_call.to_dict() for tool_call in tool_calls])}\n"
        f"Tool Outputs: {json.dumps([tool_output.to_dict() for tool_output in tool_outputs])}\n"
    )


def build_trace_context(
    simulation_id: str,
    scenario: str,
    transcript_lines: List[str],
    tool_summaries: List[str],
) -> str:
    transcript_text = "\n".join(transcript_lines)
    tool_text = "\n".join(tool_summaries)
    return (
        f"Simulation: {simulation_id}\n"
        f"Scenario: {scenario}\n"
        "Conversation:\n"
        f"{transcript_text}\n"
        "Tools:\n"
        f"{tool_text}\n"
    )


def grader_type(grader: Dict[str, Any]) -> str:
    value = grader.get("type", "")
    if not isinstance(value, str):
        return ""
    normalized = value.strip()
    return normalized or "llm_as_judge"


def run_llm_grade(
    client: OpenAI,
    model: str,
    criteria: str,
    context_text: str,
) -> Dict[str, Any]:
    instructions = (
        "You are a strict evaluator. Return JSON only with keys "
        "grade (0 or 1) and rationale (short)."
    )
    response_input = f"Criteria:\n{criteria}\n\nContext:\n{context_text}"
    # Constrain the output shape so a grader can parse both the score and the reason.
    grade_schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "grade": {"type": "integer", "enum": [0, 1]},
            "rationale": {"type": "string"},
        },
        "required": ["grade", "rationale"],
    }
    parsed = run_json_schema_grader(
        client,
        instructions,
        response_input,
        "grade_result",
        grade_schema,
        model=model,
        reasoning_effort=None,
    )
    grade = parsed.get("grade")
    if (
        type(grade) is not int
        or grade not in (0, 1)
        or not isinstance(parsed.get("rationale"), str)
    ):
        raise ValueError("The judge did not return a grade and rationale.")
    return parsed


def apply_turn_level_tool_grades(
    row_data: RunTurnResult,
    tool_call_grader_ids: List[str],
    tool_call_args_grader_ids: List[str],
) -> None:
    for grader_id in tool_call_grader_ids:
        row_data.set_grader_result(
            grader_id,
            row_data.tool_call_grade.tool_call_correctness,
            "",
        )
    for grader_id in tool_call_args_grader_ids:
        row_data.set_grader_result(
            grader_id,
            row_data.tool_call_grade.tool_call_arg_correctness,
            "",
        )


def trace_grade_row_indices(row_indices: List[int]) -> List[int]:
    if not row_indices:
        return []
    return [row_indices[-1]]


def execute_grade_job(job: Dict[str, Any]) -> Dict[str, Any]:
    try:
        with OpenAI() as client:
            return run_llm_grade(client, job["model"], job["criteria"], job["context"])
    except Exception as exc:
        # Preserve completed calls even when a judge fails. Never grade a refusal as 0.
        return {
            "error": EvalErrorInfo(
                status="failed",
                failure_stage="grading",
                error_type=type(exc).__name__,
                error_message=f"Unable to grade {job['grader_id']}. Check the judge model and access.",
            )
        }


def compute_summary(
    results: pd.DataFrame, config: RunEvalRunConfig
) -> RunEvalRunSummary:
    failed_simulations = 0
    if "status" in results.columns and "simulation_id" in results.columns:
        failed_simulations = int(
            results.loc[results["status"] == "failed", "simulation_id"].nunique()
        )
    summary: Dict[str, Any] = {
        "total_rows": int(results.shape[0]),
        "failed_simulations": failed_simulations,
    }

    add_grade_means(summary, results)
    add_numeric_summaries(
        summary,
        results,
        [
            "latency_first_audio_ms",
            "latency_first_text_ms",
            "latency_response_done_ms",
            "output_tokens",
            "output_audio_tokens",
            "output_text_tokens",
        ],
    )

    return RunEvalRunSummary.from_flat_summary(summary, config)


def order_result_columns(results: pd.DataFrame) -> pd.DataFrame:
    preferred = [
        "simulation_id",
        "assistant_model",
        "simulator_model",
        "turn_index",
        "user_text",
        "assistant_text",
        "gt_tool_call",
        "pred_tool_call",
        "tool_call_correctness",
        "gt_tool_call_arg",
        "pred_tool_call_arg",
        "tool_call_arg_correctness",
        "tool_calls",
        "tool_outputs",
        "status",
        "failure_stage",
        "error_type",
        "error_message",
        "user_audio_path",
        "assistant_audio_path",
        "latency_first_audio_ms",
        "latency_first_text_ms",
        "latency_response_done_ms",
        "output_tokens",
        "output_audio_tokens",
        "output_text_tokens",
    ]
    return order_columns(results, preferred)


async def run_simulation(
    async_client: AsyncOpenAI,
    simulation_row: pd.Series,
    args: argparse.Namespace,
    run_dir: Path,
) -> RunSimulationResult:
    simulation_path = resolve_path(
        str(simulation_row["simulation_path"]), args.data_csv.parent
    )
    simulation_id = str(simulation_row["simulation_id"])
    simulation = load_simulation(simulation_path, simulation_id)
    scenario = simulation.get("scenario", "")

    assistant_config = simulation.get("assistant", {})
    simulator_config = simulation.get("simulator", {})
    audio_config = simulation.get("audio", {})
    turns_config = simulation.get("turns", {})

    assistant_model = (
        args.assistant_model
        or args.model
        or assistant_config.get("model", DEFAULT_ASSISTANT_MODEL)
    )
    simulator_model = args.simulator_model or simulator_config.get(
        "model", DEFAULT_SIMULATOR_MODEL
    )

    assistant_prompt_path = args.assistant_system_prompt_file or args.system_prompt_file
    if assistant_prompt_path is None:
        assistant_prompt_path = resolve_path(
            assistant_config.get("system_prompt_file", ""), ROOT_DIR
        )

    assistant_tools_path = args.assistant_tools_file or args.tools_file
    if assistant_tools_path is None:
        assistant_tools_path = resolve_path(
            assistant_config.get("tools_file", ""), ROOT_DIR
        )

    simulator_prompt = args.simulator_system_prompt or simulator_config.get(
        "system_prompt", ""
    )

    if not simulator_prompt:
        raise ValueError(f"Missing simulator system_prompt in {simulation_path}")

    system_prompt = load_system_prompt(assistant_prompt_path)
    tools = load_tools(assistant_tools_path)

    input_audio_format = audio_config.get("input_format", args.input_audio_format)
    output_audio_format = audio_config.get("output_format", args.output_audio_format)
    sample_rate_hz = int(audio_config.get("sample_rate_hz", args.sample_rate_hz))
    chunk_ms = int(audio_config.get("chunk_ms", args.chunk_ms))
    real_time = args.real_time or audio_config.get("real_time", False)

    max_turns = int(turns_config.get("max_turns", 0))
    override = simulation_row.get("max_turns_override", 0)
    if override > 0:
        max_turns = override
    max_turns = max(1, max_turns)
    if args.max_turns > 0:
        max_turns = min(max_turns, args.max_turns)

    fixed_first_turn = turns_config.get("fixed_first_user_turn", "")
    tool_mocks_list = simulation.get("tool_mocks", [])
    tool_mocks = {
        entry.get("name", ""): entry.get("output", {}) for entry in tool_mocks_list
    }
    expected_tool_call = simulation.get("expected_tool_call", {})
    expected_tool_name = str(expected_tool_call.get("name", "")).strip()
    expected_tool_args = expected_tool_call.get("arguments", {})
    expected_tool_args_text = (
        _expected_args_json(expected_tool_args) if expected_tool_args != {} else ""
    )
    expected_tool = ExpectedToolCall(
        name=expected_tool_name, arguments_json=expected_tool_args_text
    )

    graders = simulation.get("graders", {})
    turn_level_graders = graders.get("turn_level", [])
    trace_level_graders = graders.get("trace_level", [])
    tool_call_grader_ids = [
        grader["id"]
        for grader in turn_level_graders
        if grader_type(grader) == "tool_call"
    ]
    tool_call_args_grader_ids = [
        grader["id"]
        for grader in turn_level_graders
        if grader_type(grader) == "tool_call_args"
    ]

    run_audio_dir = run_dir / "audio" / simulation_id
    run_events_dir = run_dir / "events"
    run_conv_dir = run_dir / "conversations"
    ensure_dir(run_audio_dir)
    ensure_dir(run_events_dir)
    ensure_dir(run_conv_dir)

    trace_path = run_events_dir / f"{simulation_id}.jsonl"
    transcript_path = run_conv_dir / f"{simulation_id}.txt"

    conversation_history: List[Dict[str, str]] = []
    transcript_lines: List[str] = []
    tool_summaries: List[str] = []

    results_rows: List[RunTurnResult] = []
    turn_grade_requests: List[Dict[str, Any]] = []
    trace_grade_requests: List[Dict[str, Any]] = []

    assistant_voice = assistant_config.get("voice", "")
    simulator_voice = simulator_config.get("voice", "")

    # Disable turn detection (VAD) for both connections so this harness controls turn
    # boundaries explicitly via `input_audio_buffer.commit()` (important for comparability).
    assistant_session: Dict[str, Any] = {
        "type": "realtime",
        "instructions": system_prompt,
        "tools": tools,
        "tool_choice": "auto",
        "audio": {
            "input": {
                "format": audio_format_config(input_audio_format, sample_rate_hz),
                "turn_detection": None,
            },
            "output": {
                "format": audio_format_config(output_audio_format, sample_rate_hz)
            },
        },
    }
    if assistant_voice:
        assistant_session["audio"]["output"]["voice"] = assistant_voice

    simulator_session: Dict[str, Any] = {
        "type": "realtime",
        "instructions": simulator_prompt,
        "tools": [],
        "tool_choice": "none",
        "audio": {
            "input": {
                "format": audio_format_config(input_audio_format, sample_rate_hz),
                "turn_detection": None,
            },
            "output": {
                "format": audio_format_config(output_audio_format, sample_rate_hz)
            },
        },
    }
    if simulator_voice:
        simulator_session["audio"]["output"]["voice"] = simulator_voice

    event_index_state = {"value": 0}

    # Keep both sessions open across turns; rely on server-side conversation state.
    async with AsyncExitStack() as stack:
        simulator_connection = await stack.enter_async_context(
            async_client.realtime.connect(model=simulator_model)
        )
        assistant_connection = await stack.enter_async_context(
            async_client.realtime.connect(model=assistant_model)
        )
        await simulator_connection.session.update(
            session=cast(RealtimeSessionCreateRequestParam, simulator_session)
        )
        await assistant_connection.session.update(
            session=cast(RealtimeSessionCreateRequestParam, assistant_session)
        )

        trace_file = stack.enter_context(trace_path.open("w", encoding="utf-8"))
        for turn_index in range(1, max_turns + 1):
            try:
                if turn_index == 1 and not fixed_first_turn:
                    raise ValueError(
                        f"Missing fixed_first_user_turn for {simulation_id}"
                    )

                simulator_prompt_text = build_simulator_prompt_text(
                    conversation_history, fixed_first_turn, turn_index
                )

                simulator_payload: Dict[str, Any] = {}
                if turn_index == 1:
                    simulator_payload["instructions"] = (
                        "Output exactly this user utterance and nothing else: "
                        f"{fixed_first_turn}"
                    )
                simulator_payload["input"] = [
                    {
                        "type": "message",
                        "role": "user",
                        "content": [
                            {"type": "input_text", "text": simulator_prompt_text}
                        ],
                    }
                ]
                # Keep simulator turns out of the assistant's conversation state.
                simulator_payload["conversation"] = "none"

                # Collect the simulator's audio/text output and log the full event stream.
                simulator_result = await collect_realtime_response(
                    simulator_connection,
                    simulator_payload,
                    log_file=trace_file,
                    event_index_state=event_index_state,
                    source="simulator",
                    turn_index=turn_index,
                )

                user_text = simulator_result["assistant_text"].strip()
                user_audio_bytes = simulator_result["output_audio_bytes"]

                user_audio_path = run_audio_dir / f"turn_{turn_index:02d}_user.wav"
                if user_text.upper() == "END_CALL":
                    if not results_rows:
                        raise ValueError(
                            "Caller ended the simulation before the first request."
                        )
                    break
                if not user_text or not user_audio_bytes or len(user_audio_bytes) % 2:
                    raise ValueError(
                        "Missing caller transcript or complete PCM16 audio."
                    )
                write_pcm16_wav(user_audio_path, user_audio_bytes, sample_rate_hz)
                transcript_lines.append(f"TURN {turn_index} USER: {user_text}")
                conversation_history.append({"role": "user", "text": user_text})

                await stream_audio_to_connection(
                    assistant_connection,
                    user_audio_bytes,
                    chunk_ms,
                    sample_rate_hz,
                    input_audio_format,
                    real_time,
                    # Pad very short utterances so the assistant reliably responds.
                    minimum_duration_seconds=0.1,
                )

                assistant_payload: Dict[str, Any] = {}

                assistant_result = await collect_realtime_response(
                    assistant_connection,
                    assistant_payload,
                    log_file=trace_file,
                    event_index_state=event_index_state,
                    source="assistant",
                    turn_index=turn_index,
                    tool_mocks=tool_mocks,
                )

                assistant_text = assistant_result["assistant_text"]
                assistant_segments = assistant_result.get("response_segments", [])
                assistant_audio_bytes = assistant_result["output_audio_bytes"]
                raw_tool_calls = assistant_result["tool_calls"]
                tool_calls = [
                    ToolCallRecord.from_mapping(tool_call)
                    for tool_call in raw_tool_calls
                ]
                tool_outputs = compute_tool_outputs(tool_calls, tool_mocks)
                tool_outputs_by_call_id = build_tool_output_by_call_id(tool_outputs)
                tool_call_grade_data = compute_tool_call_grade(
                    expected_tool.name,
                    expected_tool.arguments_json,
                    tool_calls,
                )
                tool_call_grade = ToolCallGrade.from_mapping(tool_call_grade_data)

                assistant_audio_path = (
                    run_audio_dir / f"turn_{turn_index:02d}_assistant.wav"
                )
                if assistant_audio_bytes:
                    write_pcm16_wav(
                        assistant_audio_path, assistant_audio_bytes, sample_rate_hz
                    )

                transcript_lines.extend(
                    transcript_lines_for_assistant_turn(
                        turn_index, assistant_segments, tool_outputs_by_call_id
                    )
                )
                if not assistant_segments and assistant_text:
                    # Keep backwards-compatible transcript output if no segment metadata is available.
                    transcript_lines.append(
                        f"TURN {turn_index} ASSISTANT: {assistant_text}"
                    )
                conversation_history.append(
                    {"role": "assistant", "text": assistant_text}
                )

                if tool_calls:
                    for tool_call in tool_calls:
                        tool_summaries.append(
                            f"TURN {turn_index} TOOL_CALL: {json.dumps(tool_call.to_dict())}"
                        )
                        call_id = tool_call.call_id.strip()
                        if call_id and call_id in tool_outputs_by_call_id:
                            tool_summaries.append(
                                f"TURN {turn_index} TOOL_OUTPUT: "
                                f"{json.dumps(tool_outputs_by_call_id[call_id].to_dict())}"
                            )

                turn_context = build_turn_context(
                    simulation_id,
                    scenario,
                    turn_index,
                    user_text,
                    assistant_text,
                    tool_calls,
                    tool_outputs,
                )

                usage_data = assistant_result.get("usage", {})
                output_tokens = usage_data.get("output_tokens")
                output_audio_tokens = None
                output_text_tokens = None
                if "output_token_details" in usage_data:
                    output_details = usage_data["output_token_details"]
                    output_audio_tokens = output_details.get("audio_tokens")
                    output_text_tokens = output_details.get("text_tokens")

                row_data = RunTurnResult(
                    simulation_id=simulation_id,
                    assistant_model=assistant_model,
                    simulator_model=simulator_model,
                    turn_index=turn_index,
                    user_text=user_text,
                    assistant_text=assistant_text,
                    expected_tool_call=expected_tool,
                    tool_calls=tool_calls,
                    tool_outputs=tool_outputs,
                    tool_call_grade=tool_call_grade,
                    artifact_paths=RunTurnArtifactPaths(
                        user_audio_path=user_audio_path,
                        assistant_audio_path=assistant_audio_path,
                        event_log_path=trace_path,
                    ),
                    latencies=ResultLatencies(
                        first_audio_ms=assistant_result["first_audio_time_ms"],
                        first_text_ms=assistant_result["first_text_time_ms"],
                        response_done_ms=assistant_result["response_done_time_ms"],
                    ),
                    output_tokens=OutputTokenUsage(
                        output_tokens=output_tokens,
                        output_audio_tokens=output_audio_tokens,
                        output_text_tokens=output_text_tokens,
                    ),
                )
                apply_turn_level_tool_grades(
                    row_data,
                    tool_call_grader_ids,
                    tool_call_args_grader_ids,
                )
                pending_grades = []
                for grader in turn_level_graders:
                    if grader_type(grader) != "llm_as_judge":
                        continue
                    pending_grades.append(
                        {
                            "simulation_id": simulation_id,
                            "turn_index": turn_index,
                            "grader_id": grader["id"],
                            "criteria": grader.get("criteria", ""),
                            "model": grader.get("model", args.judge_model),
                            "context": turn_context,
                        }
                    )
            except Exception as exc:
                results_rows.append(
                    build_failed_turn(
                        run_dir,
                        simulation_id,
                        turn_index,
                        assistant_model,
                        simulator_model,
                        build_error_info(exc, "turn_execution"),
                    )
                )
                # Keep completed turns and their grades. Never grade a partial trace.
                trace_level_graders = []
                break
            results_rows.append(row_data)
            turn_grade_requests.extend(pending_grades)

    trace_context = build_trace_context(
        simulation_id, scenario, transcript_lines, tool_summaries
    )

    transcript_path.write_text("\n".join(transcript_lines), encoding="utf-8")

    for grader in trace_level_graders:
        if grader_type(grader) != "llm_as_judge":
            continue
        trace_grade_requests.append(
            {
                "simulation_id": simulation_id,
                "grader_id": grader["id"],
                "criteria": grader.get("criteria", ""),
                "model": grader.get("model", args.judge_model),
                "context": trace_context,
            }
        )

    return RunSimulationResult(
        rows=results_rows,
        turn_grade_requests=turn_grade_requests,
        trace_grade_requests=trace_grade_requests,
        simulation_id=simulation_id,
        include_tool_call_columns=bool(tool_call_grader_ids),
        include_tool_call_arg_columns=bool(tool_call_args_grader_ids),
        settings={
            "assistant_model": assistant_model,
            "simulator_model": simulator_model,
            "chunk_ms": chunk_ms,
            "real_time": real_time,
            "max_turns": max_turns,
            "sample_rate_hz": sample_rate_hz,
            "input_audio_format": input_audio_format,
            "output_audio_format": output_audio_format,
            "judge_models": sorted(
                {
                    request["model"]
                    for request in turn_grade_requests + trace_grade_requests
                }
            ),
        },
    )


def record_settings(
    summary: Dict[str, Any], settings: Dict[str, Dict[str, Any]]
) -> None:
    """Keep per-case differences and summarize common values for the viewer."""
    summary["simulation_settings"] = settings
    if not settings:
        return
    for key in (
        "assistant_model",
        "simulator_model",
        "chunk_ms",
        "real_time",
        "input_audio_format",
        "output_audio_format",
        "sample_rate_hz",
    ):
        values = {case[key] for case in settings.values()}
        if len(values) == 1:
            field = key + "_default" if key.endswith("_model") else key
            summary[field] = values.pop()


async def run_evals() -> None:
    args = parse_args()

    dataset = load_simulation_index(args.data_csv)

    if "enabled" in dataset.columns:
        dataset = dataset[dataset["enabled"].astype(str).str.lower() == "true"]

    if args.max_examples > 0:
        dataset = dataset.head(args.max_examples)

    if dataset.empty:
        raise ValueError("Select at least one enabled simulation.")
    run_dir = create_run_dir(args.results_dir, args.run_name)
    run_name = run_dir.name

    all_rows: List[RunTurnResult] = []
    turn_grade_requests: List[Dict[str, Any]] = []
    trace_grade_requests: List[Dict[str, Any]] = []
    settings: Dict[str, Dict[str, Any]] = {}
    simulation_row_indices: Dict[str, List[int]] = {}
    include_tool_call_columns = False
    include_tool_call_arg_columns = False

    total_simulations = int(dataset.shape[0])
    print(f"Running run harness: {total_simulations} simulations -> {run_dir}")
    async with AsyncOpenAI() as async_client:
        for position in tqdm(range(total_simulations), desc="Run evals"):
            row = dataset.iloc[position]
            try:
                simulation_result = await run_simulation(
                    async_client, row, args, run_dir
                )
            except Exception as exc:
                error_info = build_error_info(exc, "simulation_execution")
                simulation_id = str(row.get("simulation_id", "")).strip() or "unknown"
                tqdm.write(f"[run] simulation {simulation_id} failed: {exc}")
                simulation_result = build_failed_simulation_result(
                    row, args, run_dir, error_info
                )
            rows = simulation_result.rows
            simulation_id = simulation_result.simulation_id
            if simulation_result.settings:
                settings[simulation_id] = simulation_result.settings
            include_tool_call_columns = (
                include_tool_call_columns or simulation_result.include_tool_call_columns
            )
            include_tool_call_arg_columns = (
                include_tool_call_arg_columns
                or simulation_result.include_tool_call_arg_columns
            )
            offset = len(all_rows)
            all_rows.extend(rows)
            simulation_row_indices[simulation_id] = list(
                range(offset, offset + len(rows))
            )

            for request in simulation_result.turn_grade_requests:
                row_index = offset + request["turn_index"] - 1
                turn_grade_requests.append(
                    {
                        "row_indices": [row_index],
                        "grader_id": request["grader_id"],
                        "criteria": request["criteria"],
                        "model": request["model"],
                        "context": request["context"],
                    }
                )

            for request in simulation_result.trace_grade_requests:
                row_indices = trace_grade_row_indices(
                    simulation_row_indices.get(request["simulation_id"], [])
                )
                trace_grade_requests.append(
                    {
                        "row_indices": row_indices,
                        "grader_id": request["grader_id"],
                        "criteria": request["criteria"],
                        "model": request["model"],
                        "context": request["context"],
                    }
                )

    grade_jobs = turn_grade_requests + trace_grade_requests
    if grade_jobs:
        max_workers = min(8, len(grade_jobs))
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            scores = executor.map(execute_grade_job, grade_jobs)
            for job, score in zip(grade_jobs, scores, strict=True):
                for row_index in job["row_indices"]:
                    turn = all_rows[row_index]
                    if "error" in score:
                        turn.error_info = score["error"]
                    else:
                        turn.set_grader_result(
                            job["grader_id"], score["grade"], score["rationale"]
                        )

    results_df = pd.DataFrame(
        [
            row.to_csv_row(
                include_tool_call_columns=include_tool_call_columns,
                include_tool_call_arg_columns=include_tool_call_arg_columns,
            )
            for row in all_rows
        ]
    )
    results_df = order_result_columns(results_df)
    results_csv_path = run_dir / "results.csv"
    results_df.to_csv(results_csv_path, index=False)

    summary = compute_summary(
        results_df,
        RunEvalRunConfig(
            run_name=run_name,
            assistant_model_default=args.assistant_model or args.model or "",
            simulator_model_default=args.simulator_model or "",
            input_audio_format=args.input_audio_format,
            output_audio_format=args.output_audio_format,
            chunk_ms=args.chunk_ms,
            sample_rate_hz=args.sample_rate_hz,
            real_time=args.real_time,
            data_csv=args.data_csv,
        ),
    )

    summary_path = run_dir / "summary.json"
    summary_dict = summary.to_flat_summary()
    summary_dict["total_simulations"] = total_simulations
    record_settings(summary_dict, settings)
    summary_path.write_text(json.dumps(summary_dict, indent=2), encoding="utf-8")
    if not args.skip_plots:
        render_run_plots(results_df, summary_dict, run_dir, "run harness")
    grade_keys = sorted(summary.grade_means.keys())
    grade_notes = " ".join(
        f"{key}={summary.grade_means.get(key, 0):.3f}" for key in grade_keys
    )
    print(
        "Summary:"
        f" total_rows={summary.total_rows}"
        f"{(' ' + grade_notes) if grade_notes else ''}"
    )
    print(f"Wrote results to {run_dir}")
    if (results_df["status"] != "ok").any():
        raise SystemExit(
            "At least one evaluation failed. Inspect the status and failure_stage columns."
        )


def main() -> None:
    asyncio.run(run_evals())


if __name__ == "__main__":
    main()
