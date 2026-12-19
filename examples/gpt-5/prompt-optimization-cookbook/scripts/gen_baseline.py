import re
import time
import random
from pathlib import Path
from typing import Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
from openai import APIStatusError, OpenAI

from .model_output import completed_text, unused_output

CODE_BLOCK = re.compile(r"```[ \t]*(?:[A-Za-z0-9_+\-]+)?[ \t]*\r?\n(.*?)```", re.DOTALL)


def extract_code(text: str) -> str:
    # Prefer the largest fenced code block if present
    blocks = CODE_BLOCK.findall(text)
    if blocks:
        return max(blocks, key=len).strip()
    # Fallback: strip a single leading/trailing fence if present
    stripped = re.sub(r"^\s*```[^\n]*\r?\n", "", text)
    stripped = re.sub(r"\n```[ \t]*$", "", stripped)
    return stripped.strip()


def _call_model_with_retry(
    client: OpenAI, *, model: str, dev_prompt: str, user_prompt: str, max_retries: int = 3, backoff: float = 1.0
) -> str:
    payload = {
        "model": model,
        "input": [
            {"role": "developer", "content": [{"type": "input_text", "text": dev_prompt}]},
            {"role": "user", "content": [{"type": "input_text", "text": user_prompt}]},
        ],
        "text": {"format": {"type": "text"}, "verbosity": "medium"},
        "reasoning": {"effort": "medium", "summary": "auto"},
        "tools": [],
    }
    for attempt in range(max_retries):
        try:
            resp = client.responses.create(**payload)
        except Exception as exc:
            if isinstance(exc, APIStatusError) and exc.status_code in (400, 401, 403, 404, 422):
                raise
            if attempt == max_retries - 1:
                raise
            time.sleep(backoff * (2 ** attempt) + random.random() * 0.25)
        else:
            return completed_text(resp)


def generate_baseline_topk(
    *,
    model: str,
    n_runs: int = 30,
    concurrency: int = 10,
    output_dir: Optional[str] = None,
    dev_prompt: str,
    user_prompt: str,
) -> Path:
    if not model.strip():
        raise ValueError("Choose an answer model before generating scripts.")
    if output_dir is None:
        output_dir = unused_output(Path("results_topk_baseline"))
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    def run_one(i: int) -> Path:
        text = _call_model_with_retry(
            client, model=model, dev_prompt=dev_prompt, user_prompt=user_prompt
        )
        path = out / f"run_{i:02d}.py"
        code = extract_code(text)
        if not code:
            raise ValueError("The response had no script.")
        path.write_text(code, encoding="utf-8")
        return path

    if n_runs > 0:
        with OpenAI() as client, ThreadPoolExecutor(max_workers=concurrency) as pool:
            # Check the model and request settings with the actual first script.
            print(f"[1/{n_runs}] Wrote {run_one(1)}")
            futures = [pool.submit(run_one, i) for i in range(2, n_runs + 1)]
            for written, future in enumerate(as_completed(futures), 2):
                print(f"[{written}/{n_runs}] Wrote {future.result()}")
    print(f"Done. Saved {n_runs} files to: {out.resolve()}")
    return out
