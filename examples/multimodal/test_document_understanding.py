"""Run the document notebook locally with bundled assets and mocked responses."""

import base64
import io
import json
import unittest
from contextlib import chdir
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

NOTEBOOK = Path(__file__).with_name("document_and_multimodal_understanding_tips.ipynb")


def respond(**request):
    boxes = [
        {"label": "vehicle_1_license_plate", "bbox": [50, 75, 150, 125]},
        {"label": "vehicle_2_license_plate", "bbox": [200, 300, 400, 350]},
    ]
    name = request.get("text", {}).get("format", {}).get("name")
    result = {"b": boxes} if name == "plate_bboxes" else {}
    return SimpleNamespace(output_text=json.dumps(result))


class DocumentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scope = {}
        with (
            chdir(NOTEBOOK.resolve().parent),
            patch("IPython.display.display"),
            patch("openai.OpenAI") as client,
            patch(
                "tempfile.NamedTemporaryFile",
                side_effect=AssertionError("unexpected disk crop"),
            ),
        ):
            cls.api = client.return_value
            cls.api.files.create.return_value.id = "file-test"
            cls.api.responses.create.side_effect = respond
            notebook = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
            for cell in notebook["cells"]:
                if cell["cell_type"] == "code":
                    # Execute only the checked-in notebook.
                    exec("".join(cell["source"]), cls.scope)  # noqa: S102

    def test_uploaded_form_has_expiry_and_is_used_by_the_tool(self):
        self.api.files.create.assert_called_once()
        self.assertEqual(
            self.api.files.create.call_args.kwargs["expires_after"],
            {"anchor": "created_at", "seconds": 3600},
        )
        requests = self.api.responses.create.call_args_list
        self.assertEqual(len(requests), 7)
        tool = requests[-2].kwargs["tools"][0]
        self.assertEqual(tool["container"]["file_ids"], ["file-test"])

    def test_inline_png_matches_displayed_crop(self):
        request = self.api.responses.create.call_args.kwargs
        url = request["input"][0]["content"][1]["image_url"]
        prefix, data = url.split(",", 1)
        self.assertEqual(prefix, "data:image/png;base64")
        with Image.open(io.BytesIO(base64.b64decode(data, validate=True))) as decoded:
            self.assertEqual(decoded.format, "PNG")
            self.assertEqual(decoded.size, self.scope["crop"].size)
            self.assertEqual(decoded.tobytes(), self.scope["crop"].tobytes())


if __name__ == "__main__":
    unittest.main()
