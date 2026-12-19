from pathlib import Path
from typing import Optional

from .gen_baseline import generate_baseline_topk
from .model_output import unused_output


def generate_optimized_topk(
    *,
    model: str,
    n_runs: int = 30,
    concurrency: int = 10,
    output_dir: Optional[str] = None,
    dev_prompt: str,
    user_prompt: str,
) -> Path:
    """Use the same model check and request settings for the optimized prompt."""
    if output_dir is None:
        output_dir = unused_output(Path("results_topk_optimized"))
    return generate_baseline_topk(
        model=model,
        n_runs=n_runs,
        concurrency=concurrency,
        output_dir=output_dir,
        dev_prompt=dev_prompt,
        user_prompt=user_prompt,
    )
