"""Realtime eval walk harness runner.

Replay saved G.711 mu-law WAV audio deterministically with fixed chunking and
manual turn commits (VAD off) to keep runs comparable.

Replay one bundled example with python walk_harness/run_realtime_evals.py --live --max-examples 1.
"""

import argparse
import asyncio
import json
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, cast

import pandas as pd
from openai import AsyncOpenAI
from openai.types.realtime import (
    RealtimeSessionCreateRequestParam,
)
from tqdm import tqdm

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared.graders import compute_tool_call_grade
from shared.metrics_utils import add_numeric_summaries, order_columns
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
    ToolCallGrade,
    ToolCallRecord,
    WalkEvalResult,
    WalkEvalRunConfig,
    WalkEvalRunSummary,
)

SHARED_DIR = ROOT_DIR / "shared"
DEFAULT_DATA_CSV = ROOT_DIR / "walk_harness" / "data" / "customer_service_synthetic.csv"
DEFAULT_RESULTS_DIR = ROOT_DIR / "walk_harness" / "results"
DEFAULT_SYSTEM_PROMPT_PATH = SHARED_DIR / "system_prompt.txt"
DEFAULT_TOOLS_PATH = SHARED_DIR / "tools.json"

DEFAULT_MODEL = DEFAULT_REALTIME_MODEL
DEFAULT_VOICE = "marin"
DEFAULT_CHUNK_MS = 20
DEFAULT_SAMPLE_RATE_HZ = 8000
DEFAULT_INPUT_AUDIO_FORMAT = "g711_ulaw"
DEFAULT_OUTPUT_AUDIO_FORMAT = "pcm16"
DEFAULT_OUTPUT_SAMPLE_RATE_HZ = 24000


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        allow_abbrev=False,
        description="Run realtime walk evals with saved-audio replay."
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
    parser.add_argument("--model", type=str, default=DEFAULT_MODEL)
    parser.add_argument(
        "--system-prompt-file", type=Path, default=DEFAULT_SYSTEM_PROMPT_PATH
    )
    parser.add_argument("--tools-file", type=Path, default=DEFAULT_TOOLS_PATH)
    parser.add_argument("--voice", type=str, default=DEFAULT_VOICE)
    parser.add_argument("--chunk-ms", type=int, default=DEFAULT_CHUNK_MS)
    parser.add_argument("--sample-rate-hz", type=int, default=DEFAULT_SAMPLE_RATE_HZ)
    parser.add_argument(
        "--input-audio-format", type=str, default=DEFAULT_INPUT_AUDIO_FORMAT
    )
    parser.add_argument(
        "--output-audio-format", type=str, default=DEFAULT_OUTPUT_AUDIO_FORMAT
    )
    parser.add_argument(
        "--output-sample-rate-hz", type=int, default=DEFAULT_OUTPUT_SAMPLE_RATE_HZ
    )
    parser.add_argument(
        "--real-time", action="store_true", help="Send audio at real-time cadence."
    )
    parser.add_argument(
        "--max-examples",
        type=int,
        default=0,
        help="Limit number of examples for quick checks.",
    )
    parser.add_argument(
        "--skip-plots",
        action="store_true",
        help="Skip rendering styled summary plots into results/<run_id>/plots/.",
    )
    args = parser.parse_args()
    if args.chunk_ms <= 0:
        parser.error("--chunk-ms must be positive.")
    if args.max_examples < 0:
        parser.error("--max-examples must be nonnegative.")
    if (
        args.input_audio_format != DEFAULT_INPUT_AUDIO_FORMAT
        or args.sample_rate_hz != DEFAULT_SAMPLE_RATE_HZ
        or args.output_audio_format != DEFAULT_OUTPUT_AUDIO_FORMAT
        or args.output_sample_rate_hz != DEFAULT_OUTPUT_SAMPLE_RATE_HZ
    ):
        parser.error("Walk expects 8 kHz mu-law input and 24 kHz PCM16 output.")
    return args


def load_system_prompt(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def load_tools(path: Path) -> List[Dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_dataset(path: Path) -> pd.DataFrame:
    return load_cases(
        path,
        "example_id",
        {"user_text", "gt_tool_call", "gt_tool_call_arg", "audio_path"},
    )


def read_ulaw_wav(audio_path: Path, expected_sample_rate_hz: int) -> bytes:
    data = audio_path.read_bytes()
    if len(data) < 12:
        raise ValueError(f"Invalid WAV header in {audio_path}")

    riff_id = data[0:4]
    wave_id = data[8:12]
    if riff_id != b"RIFF" or wave_id != b"WAVE":
        raise ValueError(f"Expected RIFF/WAVE header in {audio_path}")

    offset = 12
    fmt_info: Dict[str, int] = {}
    data_bytes = None

    while offset + 8 <= len(data):
        chunk_id = data[offset : offset + 4]
        chunk_size = struct.unpack_from("<I", data, offset + 4)[0]
        chunk_start = offset + 8
        chunk_end = chunk_start + chunk_size
        if chunk_end > len(data):
            raise ValueError(f"Invalid chunk size in {audio_path}")

        if chunk_id == b"fmt ":
            if chunk_size < 16:
                raise ValueError(f"Invalid fmt chunk in {audio_path}")
            (
                audio_format,
                num_channels,
                sample_rate_hz,
                byte_rate,
                block_align,
                bits_per_sample,
            ) = struct.unpack_from("<HHIIHH", data, chunk_start)
            fmt_info = {
                "audio_format": audio_format,
                "num_channels": num_channels,
                "sample_rate_hz": sample_rate_hz,
                "byte_rate": byte_rate,
                "block_align": block_align,
                "bits_per_sample": bits_per_sample,
            }
        elif chunk_id == b"data":
            data_bytes = data[chunk_start:chunk_end]

        offset = chunk_end if chunk_size % 2 == 0 else chunk_end + 1

    if not fmt_info:
        raise ValueError(f"Missing fmt chunk in {audio_path}")
    if not data_bytes:
        raise ValueError(f"Missing data chunk in {audio_path}")

    if fmt_info["audio_format"] != 7:
        raise ValueError(f"Expected mu-law WAV format tag 7 in {audio_path}")
    if fmt_info["num_channels"] != 1:
        raise ValueError(f"Expected mono audio in {audio_path}")
    if fmt_info["bits_per_sample"] != 8:
        raise ValueError(f"Expected 8-bit mu-law audio in {audio_path}")
    if fmt_info["sample_rate_hz"] != expected_sample_rate_hz:
        raise ValueError(
            f"Expected sample rate {expected_sample_rate_hz} Hz but got {fmt_info['sample_rate_hz']} in {audio_path}"
        )

    return data_bytes


def resolve_audio_path(audio_path_value: str, dataset_path: Path) -> Path:
    if not audio_path_value:
        raise ValueError("audio_path is empty")
    audio_path = Path(audio_path_value)
    if not audio_path.is_absolute():
        audio_path = dataset_path.parent / audio_path
    return audio_path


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


def build_failed_result(
    row: pd.Series,
    dataset_path: Path,
    events_dir: Path,
    error_info: EvalErrorInfo,
) -> WalkEvalResult:
    example_id = str(row["example_id"])
    user_text = str(row["user_text"])
    expected_tool_call = (
        "" if bool(pd.isna(row["gt_tool_call"])) else str(row["gt_tool_call"])
    )
    expected_tool_call_arg = (
        "" if bool(pd.isna(row["gt_tool_call_arg"])) else str(row["gt_tool_call_arg"])
    )
    audio_path_value = str(row.get("audio_path", "")).strip()
    if audio_path_value:
        audio_path = Path(audio_path_value)
        if not audio_path.is_absolute():
            audio_path = dataset_path.parent / audio_path
    else:
        audio_path = dataset_path.parent / "missing_audio.wav"
    event_log_path = events_dir / f"{example_id}.jsonl"
    return WalkEvalResult(
        example_id=example_id,
        user_text=user_text,
        expected_tool_call=ExpectedToolCall(
            name=expected_tool_call, arguments_json=expected_tool_call_arg
        ),
        assistant_text="",
        tool_calls=[],
        tool_call_grade=ToolCallGrade(),
        audio_path=audio_path,
        event_log_path=event_log_path,
        output_audio_path=None,
        latencies=ResultLatencies(),
        output_tokens=OutputTokenUsage(),
        error_info=error_info,
    )


async def run_single_eval(
    async_client: AsyncOpenAI,
    row: pd.Series,
    system_prompt: str,
    tools: List[Dict[str, Any]],
    run_audio_dir: Path,
    events_dir: Path,
    config: Dict[str, Any],
    dataset_path: Path,
) -> WalkEvalResult:
    example_id = str(row["example_id"])
    user_text = str(row["user_text"])
    expected_tool_call = (
        "" if bool(pd.isna(row["gt_tool_call"])) else str(row["gt_tool_call"])
    )
    expected_tool_call_arg = (
        "" if bool(pd.isna(row["gt_tool_call_arg"])) else str(row["gt_tool_call_arg"])
    )

    audio_path = resolve_audio_path(str(row["audio_path"]), dataset_path)

    if config["input_audio_format"] != "g711_ulaw":
        raise ValueError("This walk harness expects g711_ulaw input audio.")

    input_audio_bytes = read_ulaw_wav(audio_path, config["sample_rate_hz"])

    event_log_path = events_dir / f"{example_id}.jsonl"

    async with async_client.realtime.connect(model=config["model"]) as connection:
        # Disable VAD/turn detection so turn boundaries are controlled explicitly via
        # `input_audio_buffer.commit()` (keeps replay runs comparable).
        session = {
            "type": "realtime",
            "instructions": system_prompt,
            "tools": tools,
            "tool_choice": "auto",
            "output_modalities": ["audio"],
            "audio": {
                "input": {
                    "format": audio_format_config(
                        config["input_audio_format"], config["sample_rate_hz"]
                    ),
                    "turn_detection": None,
                },
                "output": {
                    "format": audio_format_config(
                        config["output_audio_format"],
                        config["output_sample_rate_hz"],
                    ),
                    "voice": config["voice"],
                },
            },
        }
        await connection.session.update(
            session=cast(RealtimeSessionCreateRequestParam, session)
        )

        await stream_audio_to_connection(
            connection,
            input_audio_bytes,
            config["chunk_ms"],
            config["sample_rate_hz"],
            config["input_audio_format"],
            config["real_time"],
        )

        response_payload: Dict[str, Any] = {}
        with event_log_path.open("w", encoding="utf-8") as log_file:
            # Persist the full event stream so latency/tool-call issues are traceable.
            response_result = await collect_realtime_response(
                connection, response_payload, log_file=log_file
            )

    assistant_text = response_result["assistant_text"]
    raw_tool_calls = response_result["tool_calls"]
    tool_calls = [
        ToolCallRecord.from_mapping(tool_call) for tool_call in raw_tool_calls
    ]
    output_audio_bytes = response_result["output_audio_bytes"]
    tool_call_grade_data = compute_tool_call_grade(
        expected_tool_call, expected_tool_call_arg, tool_calls
    )
    tool_call_grade = ToolCallGrade.from_mapping(tool_call_grade_data)

    output_audio_path: Path | None = None
    if output_audio_bytes:
        example_audio_dir = run_audio_dir / example_id
        ensure_dir(example_audio_dir)
        output_audio_path = example_audio_dir / "output.wav"
        write_pcm16_wav(
            output_audio_path,
            bytes(output_audio_bytes),
            config["output_sample_rate_hz"],
        )

    usage_data = response_result["usage"]
    usage_output_tokens = usage_data.get("output_tokens", None)
    usage_output_audio_tokens = None
    usage_output_text_tokens = None
    if "output_token_details" in usage_data:
        output_details = usage_data["output_token_details"]
        usage_output_audio_tokens = output_details.get("audio_tokens")
        usage_output_text_tokens = output_details.get("text_tokens")

    return WalkEvalResult(
        example_id=example_id,
        user_text=user_text,
        expected_tool_call=ExpectedToolCall(
            name=expected_tool_call, arguments_json=expected_tool_call_arg
        ),
        assistant_text=assistant_text,
        tool_calls=tool_calls,
        tool_call_grade=tool_call_grade,
        audio_path=audio_path,
        event_log_path=event_log_path,
        output_audio_path=output_audio_path,
        latencies=ResultLatencies(
            first_audio_ms=response_result["first_audio_time_ms"],
            first_text_ms=response_result["first_text_time_ms"],
            response_done_ms=response_result["response_done_time_ms"],
        ),
        output_tokens=OutputTokenUsage(
            output_tokens=usage_output_tokens,
            output_audio_tokens=usage_output_audio_tokens,
            output_text_tokens=usage_output_text_tokens,
        ),
    )


def compute_summary(
    results: pd.DataFrame, config: WalkEvalRunConfig
) -> WalkEvalRunSummary:
    failed_examples = 0
    if "status" in results.columns:
        failed_examples = int((results["status"] == "failed").sum())
    summary: Dict[str, Any] = {
        "total_examples": int(results.shape[0]),
        "failed_examples": failed_examples,
        "grade_mean": (
            float(results["grade"].mean())
            if "grade" in results.columns and not results.empty
            else 0.0
        ),
    }
    if "tool_call_correctness" in results.columns and not results.empty:
        summary["tool_call_correctness_mean"] = float(
            results["tool_call_correctness"].mean()
        )
    if "tool_call_arg_correctness" in results.columns and not results.empty:
        summary["tool_call_arg_correctness_mean"] = float(
            results["tool_call_arg_correctness"].mean()
        )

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

    return WalkEvalRunSummary.from_flat_summary(summary, config)


def order_result_columns(results: pd.DataFrame) -> pd.DataFrame:
    preferred = [
        "example_id",
        "user_text",
        "assistant_text",
        "gt_tool_call",
        "pred_tool_call",
        "tool_call_correctness",
        "gt_tool_call_arg",
        "pred_tool_call_arg",
        "tool_call_arg_correctness",
        "grade",
        "tool_calls",
        "status",
        "failure_stage",
        "error_type",
        "error_message",
        "event_log_path",
        "audio_path",
        "output_audio_path",
        "latency_first_audio_ms",
        "latency_first_text_ms",
        "latency_response_done_ms",
        "output_tokens",
        "output_audio_tokens",
        "output_text_tokens",
    ]
    return order_columns(results, preferred)


async def run_evals() -> None:
    args = parse_args()

    system_prompt = load_system_prompt(args.system_prompt_file)
    tools = load_tools(args.tools_file)
    dataset = load_dataset(args.data_csv)

    if args.max_examples > 0:
        dataset = dataset.head(args.max_examples)

    run_dir = create_run_dir(args.results_dir, args.run_name)
    run_name = run_dir.name
    run_audio_dir = run_dir / "audio"
    run_events_dir = run_dir / "events"
    ensure_dir(run_audio_dir)
    ensure_dir(run_events_dir)

    config = {
        "model": args.model,
        "chunk_ms": args.chunk_ms,
        "sample_rate_hz": args.sample_rate_hz,
        "input_audio_format": args.input_audio_format,
        "output_audio_format": args.output_audio_format,
        "output_sample_rate_hz": args.output_sample_rate_hz,
        "real_time": args.real_time,
        "voice": args.voice,
    }

    results: List[WalkEvalResult] = []
    total_examples = int(dataset.shape[0])
    print(f"Running walk evals: {total_examples} examples -> {run_dir}")
    async with AsyncOpenAI() as async_client:
        for _, row in tqdm(dataset.iterrows(), total=total_examples, desc="Walk evals"):
            try:
                result = await run_single_eval(
                    async_client,
                    row,
                    system_prompt,
                    tools,
                    run_audio_dir,
                    run_events_dir,
                    config,
                    args.data_csv,
                )
            except Exception as exc:
                error_info = build_error_info(exc, "example_execution")
                tqdm.write(f"[walk] example {row['example_id']} failed: {exc}")
                result = build_failed_result(
                    row, args.data_csv, run_events_dir, error_info
                )
            results.append(result)

    results_df = pd.DataFrame(
        [
            result.to_csv_row(
                include_tool_call_columns=True,
                include_tool_call_arg_columns=True,
            )
            for result in results
        ]
    )
    results_df = order_result_columns(results_df)
    results_csv_path = run_dir / "results.csv"
    results_df.to_csv(results_csv_path, index=False)

    summary = compute_summary(
        results_df,
        WalkEvalRunConfig(
            run_name=run_name,
            model=args.model,
            voice=args.voice,
            chunk_ms=args.chunk_ms,
            sample_rate_hz=args.sample_rate_hz,
            input_audio_format=args.input_audio_format,
            output_audio_format=args.output_audio_format,
            output_sample_rate_hz=args.output_sample_rate_hz,
            real_time=args.real_time,
            data_csv=args.data_csv,
            system_prompt_file=args.system_prompt_file,
            tools_file=args.tools_file,
        ),
    )

    summary_path = run_dir / "summary.json"
    summary_dict = summary.to_flat_summary()
    summary_path.write_text(json.dumps(summary_dict, indent=2), encoding="utf-8")
    if not args.skip_plots:
        render_run_plots(results_df, summary_dict, run_dir, "walk harness")
    print(
        "Summary:"
        f" grade_mean={summary.grade_mean:.3f}"
        f" tool_call_correctness_mean={summary.tool_call_correctness_mean or 0:.3f}"
        f" tool_call_arg_correctness_mean={summary.tool_call_arg_correctness_mean or 0:.3f}"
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
