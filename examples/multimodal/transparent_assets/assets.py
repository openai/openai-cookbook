"""Check transparent PNGs and compare each asset on two backgrounds."""

import argparse
import base64
import os
import sys
import zlib
from pathlib import Path
from tempfile import mkdtemp

import png
from openai import OpenAI, OpenAIError

if sys.flags.safe_path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from prompts import ASSETS  # noqa: E402

MODEL = "gpt-image-2.6-flare"
HERE = Path(__file__).resolve().parent
BUNDLED = HERE.parent / "images" / "transparent-image-assets"


def inspect_png(data: bytes, size: str | None = None) -> float:
    """Return the percentage of fully transparent pixels for this exercise."""
    try:
        width, height, rows, info = png.Reader(bytes=data).read()
        if (
            info["planes"] != 4
            or info["bitdepth"] != 8
            or info["interlace"]
            or not 0 < width <= 2048
            or not 0 < height <= 2048
            or (size is not None and f"{width}x{height}" != size)
        ):
            raise ValueError(
                "Expected a non-interlaced 8-bit RGBA PNG of the requested size."
            )
        # PyPNG can read the first frame of an animation. Require a static file
        # and bound the decompressed input before decoding its rows.
        decoder = zlib.decompressobj()
        remaining = height * (1 + width * 4)
        for kind, payload in png.Reader(bytes=data).chunks():
            if kind == b"acTL":
                raise ValueError("Expected a single image.")
            if kind == b"IDAT":
                remaining -= len(decoder.decompress(payload, remaining + 1))
                if remaining < 0 or decoder.unused_data:
                    raise ValueError("Too much pixel data.")
        if remaining or not decoder.eof:
            raise ValueError("Incomplete pixel data.")

        clear = visible = 0
        for row in rows:
            alpha = row[3::4]
            clear += alpha.count(0)
            visible += sum(value >= 128 for value in alpha)
    except (EOFError, png.Error, zlib.error) as exc:
        raise ValueError("Invalid PNG.") from exc
    pixels = width * height
    if min(clear, visible) < 0.01 * pixels:
        raise ValueError("Expected both clear background and visible artwork.")
    return 100 * clear / pixels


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
        percentage = inspect_png(data, size)
        # A failed write or close must never leave a partial PNG under its final name.
        pending = output / f"{name}.png.tmp"
        stream = pending.open("xb")
        try:
            with stream as file:
                if file.write(data) != len(data):
                    raise OSError("Incomplete PNG write.")
            pending.rename(output / f"{name}.png")
        except OSError:
            pending.unlink(missing_ok=True)
            raise
        percentages[name] = percentage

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
        action="extend",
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
