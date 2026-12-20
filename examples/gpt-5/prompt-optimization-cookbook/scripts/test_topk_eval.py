import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from topk_eval import evaluate_folder


def test_evaluate_folder_empty_directory(tmp_path: Path, capsys) -> None:
    summary = evaluate_folder(str(tmp_path), k=5, scale_tokens=100)

    assert summary["total_runs"] == 0
    assert summary["successes"] == 0
    assert summary["avg_exec_time_s"] is None
    assert summary["avg_peak_mem_kb"] is None
    assert summary["exact_matches"] == 0
    assert summary["sorted_correctly"] == 0
    assert summary["violations"] == 0

    summary_txt = (tmp_path / "run_results_topk_summary.txt").read_text(encoding="utf-8")
    assert "Compilation/Execution Success: 0/0 (0.00%)" in summary_txt
    assert "Compilation/Execution Success: 0/0 (0.00%)" in capsys.readouterr().out


def test_evaluate_folder_single_valid_script(tmp_path: Path) -> None:
    script = tmp_path / "run_01.py"
    script.write_text(
        "import re\n"
        "from collections import Counter\n"
        "tokens = re.findall(r'[a-z0-9]+', text.lower())\n"
        "items = sorted(Counter(tokens).items(), key=lambda x: (-x[1], x[0]))\n"
        "top_k = items[:k]\n",
        encoding="utf-8",
    )

    summary = evaluate_folder(str(tmp_path), k=5, scale_tokens=100)

    assert summary["total_runs"] == 1
    assert summary["successes"] == 1
    assert summary["exact_matches"] == 1
    assert summary["sorted_correctly"] == 1
    assert summary["violations"] == 0

    summary_txt = (tmp_path / "run_results_topk_summary.txt").read_text(encoding="utf-8")
    assert "Compilation/Execution Success: 1/1 (100.00%)" in summary_txt
