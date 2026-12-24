"""Validate all bundled Realtime inputs offline."""

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from shared.scripts.validate_eval_input import DEFAULT_INPUT_PATHS, validate_input


def main() -> None:
    for harness, dataset in DEFAULT_INPUT_PATHS.items():
        validate_input(harness, dataset)
        print(f"Validated {harness} input: {dataset.name}")


if __name__ == "__main__":
    main()
