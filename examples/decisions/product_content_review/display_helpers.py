"""Image encoding and display helpers for the product-content review notebook."""

import base64
import io
import json
from html import escape
from pathlib import Path

from IPython.display import HTML, Markdown, display
from PIL import Image as PillowImage

ROOT = Path(__file__).resolve().parent


def show_json(title, value):
    text = json.dumps(value, indent=2, ensure_ascii=False)
    display(Markdown(f"#### {title}\n\n```json\n{text}\n```"))


def show_images(items):
    figures = []
    for label, filename in items:
        # Compress only the display preview; keep the API input unchanged.
        with PillowImage.open(ROOT / filename) as image:
            image.thumbnail((680, 420))
            buffer = io.BytesIO()
            image.convert("RGB").save(buffer, format="JPEG", quality=85)
        preview = base64.b64encode(buffer.getvalue()).decode()
        figures.append(
            f"<td style='width:{100 / len(items)}%;padding:10px;vertical-align:top'>"
            f"<strong>{escape(label)}</strong><br>"
            f"<img src='data:image/jpeg;base64,{preview}' alt='{escape(label)}' "
            f"style='width:100%;max-height:420px;object-fit:contain'></td>"
        )
    display(
        HTML(
            "<table style='width:100%;table-layout:fixed'><tr>"
            + "".join(figures)
            + "</tr></table>"
        )
    )


def show_result(answers, action):
    rows = "".join(
        f"<tr><td>{escape(answer['name'])}</td><td>{escape(answer['choice'])}</td>"
        f"<td>{answer['confidence'] if answer['confidence'] is not None else 'Unavailable'}</td></tr>"
        for answer in answers
    )
    display(
        HTML(
            "<h4>Result</h4><table><tr><th>Check</th><th>API answer</th>"
            "<th>API confidence</th></tr>" + rows + "</table>"
        )
    )
    print("APPLICATION NEXT STEP:", action)


def image_url(relative_path):
    """Encode a PNG or JPEG as a data URL without changing its bytes."""
    data = (ROOT / relative_path).read_bytes()
    with PillowImage.open(io.BytesIO(data)) as image:
        if image.format not in ("PNG", "JPEG"):
            raise ValueError(f"Expected a PNG or JPEG image, got {image.format}")
        mime_type = PillowImage.MIME[image.format]

    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def request_preview(value):
    """Show request fields without printing base64 image bytes."""
    if isinstance(value, dict):
        return {
            key: (
                "[inline image bytes omitted]"
                if key == "image_url"
                else request_preview(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [request_preview(item) for item in value]
    return value
