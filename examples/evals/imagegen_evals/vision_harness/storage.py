from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4


@dataclass
class OutputStore:
    """Store PNGs in one folder. Labels and prompts belong in the report only."""

    root: Path

    def run_dir(self, test_id: str, model_label: str) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        return self.root

    def new_basename(self, prefix: str) -> str:
        return uuid4().hex

    def save_png(
        self, run_dir: Path, basename: str, idx: int, png_bytes: bytes
    ) -> Path:
        out = run_dir / f"{basename}_{idx}.png"
        with out.open("xb") as file:
            file.write(png_bytes)
        return out
