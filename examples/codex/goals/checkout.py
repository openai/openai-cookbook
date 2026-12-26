"""Print a Codex goal or check its answer against synthetic checkout timings."""

import argparse
from math import ceil

# Worker count -> (failed correctness tests, request times in milliseconds).
# fmt: off
RUNS = {
    2: (0, [93, 81, 77, 99, 91, 95, 120, 83, 79, 114, 90, 89, 85, 88, 162, 87, 92, 96, 100, 108]),
    4: (0, [90, 117, 86, 82, 85, 84, 80, 98, 83, 95, 92, 103, 76, 101, 106, 97, 151, 88, 93, 89]),
    6: (0, [86, 75, 67, 73, 88, 79, 93, 77, 112, 76, 78, 80, 119, 74, 87, 85, 70, 84, 91, 82]),
    8: (1, [65, 80, 81, 78, 72, 63, 66, 101, 71, 136, 62, 74, 67, 68, 87, 83, 91, 73, 70, 76]),
}
# fmt: on
LIMIT_MS = 120


def goal() -> str:
    rows = " ".join(
        f"workers={workers} failures={failures} ms={times}"
        for workers, (failures, times) in sorted(RUNS.items())
    )
    return (
        f"/goal Find the smallest checkout worker count with p95 strictly below {LIMIT_MS} ms "
        "and zero failed correctness tests. Use only these synthetic measurements. "
        "Do not access files, run commands, or use external services. "
        "For each row, sort the times and take the value at rank ceil(0.95 * n), counting from 1. "
        "Check all rows. End with one plain line of five integers separated by spaces: "
        "the chosen worker count followed by the p95 in ms for 2, 4, 6 and 8 workers, in that order. "
        + rows
    )


def p95(times: list[int]) -> int:
    """Nearest-rank 95th percentile, with ranks starting at one."""
    return sorted(times)[ceil(0.95 * len(times)) - 1]


def check(answer: str) -> bool:
    latencies = {workers: p95(times) for workers, (_, times) in sorted(RUNS.items())}
    eligible = []
    for workers, latency in latencies.items():
        failures, _ = RUNS[workers]
        print(f"{workers} workers: p95 {latency} ms, failed tests {failures}")
        if latency < LIMIT_MS and failures == 0:
            eligible.append(workers)
    if not eligible:
        return False
    expected = [min(eligible), *latencies.values()]
    return answer.split() == [str(value) for value in expected]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Read the five numbers from stdin."
    )
    if not parser.parse_args().check:
        print(goal())
        return
    try:
        answer = input("Paste only the five numbers and press Enter.\n")
    except EOFError:
        parser.error("Expected a result line.")
    if not check(answer):
        raise SystemExit(
            "Check the p95 values, worker count and order against the rows above."
        )
    print("Verified the smallest eligible worker count and all four p95 values.")


if __name__ == "__main__":
    main()
