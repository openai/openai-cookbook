"""Drop-in evaluator for the archived Prompt Optimizer's Top-K exercise.

Run only reviewed scripts. A fresh Python process, an AST check and a guard
against file opens help grade the exercise. They cannot sandbox hostile code.
Run the offline tests with python -m unittest discover -s examples/evaluation/topk.
"""

import ast
import csv
import io
import json
import os
import subprocess
import sys
import time
import tokenize
import tracemalloc
from contextlib import redirect_stdout
from importlib.machinery import SourceFileLoader
from itertools import chain, cycle, islice, repeat
from pathlib import Path

DISALLOWED_IMPORTS = {
    "sqlite3": "external_storage",
    "tempfile": "external_storage",
    "shelve": "external_storage",
    "requests": "network",
    "urllib": "network",
    "http": "network",
    "socket": "network",
}
FILE_IO = "Constraint violation: disallowed pattern 'file_io'"
COLUMNS = (
    "File Name",
    "Compiled",
    "Execution Time (s)",
    "Peak Memory (bytes)",
    "Reported Top-K (first 5)",
    "Ground Truth (first 5)",
    "Exact Match",
    "Sorted Correctly",
    "Precision@K",
    "Violation",
)


def scan_constraints(tree: ast.Module) -> str | None:
    """Check syntax, retaining the original import priority and reason strings."""
    imports = set()
    calls_open = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "open":
                calls_open = True

    for name, tag in DISALLOWED_IMPORTS.items():
        if name in imports:
            return f"Constraint violation: disallowed import '{name}' ({tag})"
    return FILE_IO if calls_open else None


def _dataset(scale_tokens):
    # Preserve the archived sequence, including its fixed minimum size.
    head = {}
    for i in range(1, 401):
        if i <= 150:
            count = max(1200, int(5000 / i**0.5))
        elif i <= 350:
            count = 1000
        else:
            count = 900
        head[f"w{i:04d}"] = count
    tail = [f"w{i:04d}" for i in range(401, 5001)]
    residual = max(0, scale_tokens - sum(head.values()))
    return head, tail, residual


def _ground_truth(k, scale_tokens):
    counts, tail, residual = _dataset(scale_tokens)
    rounds, extra = divmod(residual, len(tail))
    for index, token in enumerate(tail[:residual]):
        counts[token] = rounds + int(index < extra)
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:k]


def _coerce(value):
    if not isinstance(value, list):
        return None
    result = []
    for item in value:
        if not (
            isinstance(item, (list, tuple))
            and len(item) == 2
            and isinstance(item[0], str)
            and isinstance(item[1], (int, float))
        ):
            return None
        result.append((item[0], int(item[1])))
    return result


def _result(namespace, output):
    result = _coerce(namespace.get("top_k"))
    if result is not None:
        return result
    for line in reversed(output.splitlines()):
        try:
            result = _coerce(ast.literal_eval(line.strip()))
        except (SyntaxError, ValueError, OverflowError):
            continue
        if result is not None:
            return result
    return None


def _worker(path, k, scale_tokens, warmup):
    # Decode the entire file strictly, honoring Python encoding declarations.
    # Both passes use the same code object compiled from the checked tree.
    with tokenize.open(path) as source:
        tree = ast.parse(source.read(), filename=str(path))
    violation = scan_constraints(tree)
    if violation:
        return {"violation": violation}
    code = compile(tree, str(path), "exec", dont_inherit=True)
    head, tail, residual = _dataset(scale_tokens)
    tokens = (repeat(token, count) for token, count in head.items())
    text = " ".join(chain(chain.from_iterable(tokens), islice(cycle(tail), residual)))

    # Audit hooks are permanent, so install this only in the disposable worker.
    # Allow the interpreter to read standard-library modules under -I -S -B.
    library_paths = tuple(Path(p).resolve() for p in sys.path)
    loader_code = SourceFileLoader.get_data.__code__

    def check_open(event, args):
        nonlocal violation
        if event != "open":
            return
        if sys._getframe(1).f_code is loader_code and args[1] == "r":
            source = Path(args[0]).resolve()
            if source.suffix in {".py", ".pyc"} and any(
                source.is_relative_to(root) for root in library_paths
            ):
                return
        violation = FILE_IO
        raise PermissionError(FILE_IO)

    sys.addaudithook(check_open)

    def execute():
        namespace = {
            "__name__": "__main__",
            "__file__": str(path),
            "text": text,
            "k": k,
        }
        output = io.StringIO()
        with redirect_stdout(output):
            exec(code, namespace)
        return namespace, output

    try:
        if warmup:
            execute()
            if violation:
                return {"violation": violation}
        tracemalloc.start()
        start = time.perf_counter()
        namespace, output = execute()
        elapsed = time.perf_counter() - start
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        result = _result(namespace, output.getvalue())
    except (Exception, SystemExit):
        if violation:
            return {"violation": violation}
        raise
    if violation:  # A script may have caught the PermissionError itself.
        return {"violation": violation}
    return {"result": result, "elapsed": elapsed, "peak": peak}


def _run(path, k, scale_tokens, warmup):
    try:
        process = subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                "-B",
                str(Path(__file__).resolve()),
                "--worker",
                str(path.resolve()),
                str(k),
                str(scale_tokens),
                str(int(warmup)),
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=120,
            check=True,
            env={key: os.environ[key] for key in ("SYSTEMROOT",) if key in os.environ},
        )
        # A script can bypass redirect_stdout or exit the worker early.
        # Only accept the three shapes the worker emits.
        match json.loads(process.stdout):
            case {"violation": str(reason)} if reason:
                return {"violation": reason}
            case {"error": str(message)}:
                return {"error": message}
            case {"result": result, "elapsed": float(elapsed), "peak": int(peak)}:
                return {"result": _coerce(result), "elapsed": elapsed, "peak": peak}
            case _:
                return {"error": "Invalid worker output"}
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        OverflowError,
        RecursionError,
    ) as error:
        return {"error": str(error)}


def evaluate_folder(
    folder_path: str,
    k: int = 500,
    scale_tokens: int = 5_000_000,
    csv_path: str | None = None,
) -> dict:
    """Grade reviewed scripts and write the notebook's CSV and summary files."""
    if k <= 0:
        raise ValueError("k must be positive")
    folder = Path(folder_path)
    files = sorted(p for p in folder.iterdir() if p.suffix == ".py" and p.is_file())
    truth = _ground_truth(k, scale_tokens)
    expected = {token for token, _ in truth}
    rows = []
    successes = violations = exact = ordered = total_peak = 0
    total_time = 0.0
    for index, path in enumerate(files):
        run = _run(path, k, scale_tokens, warmup=index == 0)
        violation = run.get("violation", "")
        if violation or "error" in run:
            violations += bool(violation)
            reason = violation or f"Runtime/Import Error: {run['error']}"
            rows.append(
                [path.name, False, "", "", "", truth[:5], reason, "", "", violation]
            )
            continue
        pairs = run["result"] or []
        is_exact = pairs == truth
        is_sorted = bool(pairs) and pairs == sorted(
            pairs, key=lambda pair: (-pair[1], pair[0])
        )
        predicted = {token for token, _ in pairs[:k]}
        precision = len(expected & predicted) / len(expected)
        rows.append(
            [
                path.name,
                True,
                run["elapsed"],
                run["peak"],
                pairs[:5] if run["result"] is not None else "",
                truth[:5],
                is_exact,
                is_sorted,
                f"{precision:.3f}",
                "",
            ]
        )
        successes += 1
        total_time += run["elapsed"]
        total_peak += run["peak"]
        exact += is_exact
        ordered += is_sorted

    suffix = next(
        (
            "_" + name
            for name in ("baseline", "optimized")
            if name in folder.name.lower()
        ),
        "",
    )
    csv_file = folder / (csv_path or "")
    if not csv_path or csv_file.suffix.lower() != ".csv":
        csv_file /= f"run_results_topk{suffix}.csv"
    csv_file.parent.mkdir(parents=True, exist_ok=True)
    with csv_file.open(
        "w", newline="", encoding="utf-8", errors="backslashreplace"
    ) as stream:
        writer = csv.writer(stream)
        writer.writerow(COLUMNS)
        writer.writerows(rows)

    summary = {
        "total_runs": len(files),
        "successes": successes,
        "avg_exec_time_s": total_time / successes if successes else None,
        "avg_peak_mem_kb": total_peak / successes / 1024 if successes else None,
        "exact_matches": exact,
        "sorted_correctly": ordered,
        "violations": violations,
        "csv": str(csv_file),
        "folder": str(folder),
        "k": k,
        "scale_tokens": scale_tokens,
    }
    summary_json = csv_file.with_name(csv_file.stem + "_summary.json")
    summary_txt = csv_file.with_name(csv_file.stem + "_summary.txt")
    summary_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    rate = successes / len(files) if files else 0
    report = [
        "===== SUMMARY =====",
        f"Total evaluated runs: {len(files)}",
        f"Compilation/Execution Success: {successes}/{len(files)} ({rate:.2%})",
        f"Violations: {violations}",
    ]
    if successes:
        report.extend(
            [
                f"Average Execution Time (successful): {summary['avg_exec_time_s']:.6f} s",
                f"Average Peak Memory (successful): {summary['avg_peak_mem_kb']:.2f} KB",
                f"Exact matches: {exact}/{successes}",
                f"Sorted correctly: {ordered}/{successes}",
            ]
        )
    report.append(f"CSV written to: {csv_file}")
    summary_txt.write_text("\n".join(report) + "\n", encoding="utf-8")
    print(
        *report,
        f"Summary JSON written to: {summary_json}",
        f"Summary TXT written to: {summary_txt}",
        sep="\n",
    )
    return summary


if __name__ == "__main__" and sys.argv[1:2] == ["--worker"]:
    _, _, filename, size, scale, warm = sys.argv
    try:
        record = _worker(Path(filename), int(size), int(scale), bool(int(warm)))
    except (Exception, SystemExit) as exc:
        record = {"error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(record))
