"""Read only the public fixtures and keep cropped pixels in memory."""

import hashlib
from io import BytesIO
from pathlib import Path
from typing import Annotated, Literal

import png
from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parents[3]
# Review the crop before accepting a new version of the source form.
FIXTURES = {
    "form": (
        "images/3C_insurance_form.png",
        "00b8732277aa4ea93251efb382b656176a5b6fa1d4c7854263ab75f2fcd1c11b",
    ),
    "chart": (
        "images/NotRealCorp_chart.png",
        "3a43c1666d2eb855b01b5fb7d27bc15a4886cf308417eeacd7818623bfc7e95a",
    ),
    "page": (
        "examples/multimodal/images/newspaper.png",
        "1c29e529821a18705ee3cdaee8421cb9975a448bfd95eac711105dc4b659219e",
    ),
    "plan": (
        "examples/multimodal/images/apartment_floorplan.png",
        "13423fc01a073acdc14f4ca1bb0c1593c2268afbfdd531abd6eed8b1b41217c9",
    ),
    "bracket": (
        "examples/multimodal/images/bracket.png",
        "3050d14cf83a2343a5c3c404c5370e1211d62e3d04dd1a7895b9fb7227773703",
    ),
}
PROPERTY_SECTION = (110, 980, 1680, 1245)
GRID = 999
Coordinate = Annotated[int, Field(ge=0, le=GRID, strict=True)]


class Region(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: Literal["square_feet", "year_built"]
    box: list[Coordinate] = Field(min_length=4, max_length=4)


class Regions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fields: list[Region] = Field(min_length=2, max_length=2)


def crop(image, bounds):
    """Use half-open pixel bounds. Re-encode just these pixels without metadata."""
    x0, y0, x1, y1 = bounds
    width, height, rows, _ = png.Reader(bytes=image).asRGBA8()
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
        raise ValueError("Crop outside image or empty.")
    with BytesIO() as buffer:
        png.Writer(x1 - x0, y1 - y0, greyscale=False, alpha=True).write(
            buffer, (row[4 * x0 : 4 * x1] for i, row in enumerate(rows) if y0 <= i < y1)
        )
        return buffer.getvalue()


def fixture(name):
    path, digest = FIXTURES[name]
    image = (ROOT / path).read_bytes()
    if hashlib.sha256(image).hexdigest() != digest:
        raise ValueError(f"Review the changed {name} fixture before sending it.")
    return crop(image, PROPERTY_SECTION) if name == "form" else image


def boxes_in_pixels(regions, width, height):
    """Map inclusive 0–999 endpoints to half-open pixel bounds."""
    if {field.label for field in regions.fields} != {"square_feet", "year_built"}:
        raise ValueError("Expected each property label exactly once.")
    boxes = {}
    for field in regions.fields:
        left, top, right, bottom = [
            round(v * (size - 1) / GRID)
            for v, size in zip(field.box, (width, height, width, height), strict=True)
        ]
        if right <= left or bottom <= top:
            raise ValueError("Empty or reversed region.")
        boxes[field.label] = (left, top, right + 1, bottom + 1)
    return boxes


def crop_year(section, regions):
    width, height = png.Reader(bytes=section).read()[:2]
    boxes = boxes_in_pixels(regions, width, height)
    # The two reference points are inside the handwritten values on this
    # specific crop. Reject swapped labels and whole-page "solutions".
    for label, (x, y) in {
        "square_feet": (1018, 114),
        "year_built": (1433, 114),
    }.items():
        x0, y0, x1, y1 = boxes[label]
        if not (
            x0 <= x < x1
            and y0 <= y < y1
            and 40 <= x1 - x0 <= 200
            and 12 <= y1 - y0 <= 100
        ):
            raise ValueError(f"Check the {label} box against the property section.")
    left, top, right, bottom = boxes["year_built"]
    pad = round((bottom - top) * 0.3)
    return crop(
        section,
        (
            max(left - pad, 0),
            max(top - pad, 0),
            min(right + pad, width),
            min(bottom + pad, height),
        ),
    )
