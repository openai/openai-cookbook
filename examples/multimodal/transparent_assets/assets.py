"""Check transparent PNGs and compare each asset on two backgrounds."""

import argparse
import base64
import os
import sys
from io import BytesIO
from pathlib import Path
from tempfile import mkdtemp

from openai import OpenAI, OpenAIError
from PIL import Image

if sys.flags.safe_path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from prompts import ASSETS  # noqa: E402

MODEL = "gpt-image-2.6-flare"
HERE = Path(__file__).resolve().parent
BUNDLED = HERE.parent / "images" / "transparent-image-assets"


def inspect_png(data: bytes, size: str | None = None) -> float:
    """Return the percentage of fully transparent pixels for this exercise."""
    with Image.open(BytesIO(data), formats=("PNG",)) as image:
        if (
            image.mode != "RGBA"
            or image.is_animated
            or max(image.size) > 2048
            or (size and f"{image.width}x{image.height}" != size)
        ):
            raise ValueError(
                "Expected a single RGBA PNG with the requested dimensions."
            )
        image.verify()
    # Reopen after verify() to check the actual pixels as well as the PNG chunks.
    with Image.open(BytesIO(data), formats=("PNG",)) as image:
        alpha = image.getchannel("A").histogram()
        pixels = image.width * image.height
        if alpha[0] < 0.01 * pixels or sum(alpha[128:]) < 0.01 * pixels:
            raise ValueError("Expected both clear background and visible artwork.")
        return 100 * alpha[0] / pixels


def generate(client: OpenAI, name: str) -> bytes:
    prompt, size = ASSETS[name]
    result = client.images.generate(
        model=MODEL,
        prompt=prompt,
        n=1,
        size=size,
        quality="high",
        output_format="png",
        background="transparent",
    )
    if not result.data or len(result.data) != 1 or not result.data[0].b64_json:
        raise ValueError("Expected one image in the response.")
    return base64.b64decode(result.data[0].b64_json, validate=True)


def preview(
    output: Path, template: str, percentages: dict[str, float], generated: list[str]
) -> None:
    # All filenames and captions come from the fixed prompt catalog.
    cards = []
    for name in ASSETS:
        label = name.replace("-", " ").capitalize()
        source = MODEL if name in generated else "Bundled"
        cards.append(
            f"<article><h3>{label}</h3>"
            f"<p>{source} · {percentages[name]:.1f}% clear</p>"
            f'<div class="pair"><img src="{name}.png" alt="{label} on cream">'
            f'<img src="{name}.png" alt="{label} on navy"></div></article>'
        )
    page = template.replace("<!-- cards -->", "\n".join(cards))
    temporary = output / "index.tmp"
    temporary.write_text(page, encoding="utf-8")
    temporary.rename(output / "index.html")


def run(names: list[str]) -> Path:
    if len(names) != len(set(names)) or not set(names).issubset(ASSETS):
        raise ValueError("Choose each catalog name at most once.")
    if names and not os.environ.get("OPENAI_API_KEY", "").strip():
        raise ValueError("Set OPENAI_API_KEY to generate images.")

    template = (HERE / "preview.html").read_text(encoding="utf-8")
    if template.count("<!-- cards -->") != 1:
        raise ValueError("Expected one asset list in the preview template.")

    # Each run writes a new gallery. Never use a bundled image as a fallback
    # for a failed generation, or publish a partial gallery.
    output = Path(mkdtemp(prefix="png-review-", dir=Path.cwd()))
    percentages = {}

    def save(name: str, data: bytes, size: str | None = None) -> None:
        percentages[name] = inspect_png(data, size)
        with (output / f"{name}.png").open("xb") as file:
            file.write(data)

    try:
        # Check local files first so a missing fixture cannot waste a paid call.
        for name in ASSETS:
            if name not in names:
                save(name, (BUNDLED / f"{name}.png").read_bytes())
        if names:
            with OpenAI(max_retries=0, timeout=180) as client:
                for name in names:
                    save(name, generate(client, name), ASSETS[name][1])
        preview(output, template, percentages, names)
    except (
        OSError,
        ValueError,
        OpenAIError,
        Image.DecompressionBombError,
        SyntaxError,
    ) as error:
        # Preserve earlier successful generations if a later request failed.
        raise RuntimeError(
            f"Review stopped ({type(error).__name__}). Check access, PNGs and disk space. "
            f"Inspect partial files in {output} before paying to retry."
        ) from None
    return output / "index.html"


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--generate",
        choices=tuple(ASSETS),
        nargs="+",
        default=[],
        metavar="NAME",
        help="Make one paid request per selected asset. Choose from "
        + ", ".join(ASSETS),
    )
    args = parser.parse_args()
    try:
        path = run(args.generate)
    except (ValueError, RuntimeError, OSError) as exc:
        raise SystemExit(str(exc)) from None
    print(path)


if __name__ == "__main__":
    main()
