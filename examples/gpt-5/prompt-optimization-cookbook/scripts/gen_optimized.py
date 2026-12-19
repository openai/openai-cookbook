from pathlib import Path

from .gen_baseline import generate_baseline_topk


def generate_optimized_topk(
    *,
    model: str,
    n_runs: int = 30,
    concurrency: int = 10,
    output_dir: str = "results_topk_optimized",
    dev_prompt: str,
    user_prompt: str,
) -> Path:
    """Use the same model check and request settings for the optimized prompt."""
    return generate_baseline_topk(
        model=model,
        n_runs=n_runs,
        concurrency=concurrency,
        output_dir=output_dir,
        dev_prompt=dev_prompt,
        user_prompt=user_prompt,
    )
