"""Offline regression tests for the transparent PNG example."""

import base64
import io
import os
import sys
import unittest
from contextlib import chdir, redirect_stderr, redirect_stdout
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

import assets
from prompts import ASSETS


def fixture(mode="RGBA", color=(10, 10, 10, 0), visible=0):
    # Synthetic test pixels. No image requests in this suite.
    image = Image.new(mode, (100, 100), color)
    if visible:
        image.putdata([(0, 0, 0, 255)] * visible + [color] * (10_000 - visible))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


class Sources(HTMLParser):
    def __init__(self):
        super().__init__()
        self.names = []

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            self.names.append(dict(attrs)["src"])


class PngTests(unittest.TestCase):
    def test_requires_visible_artwork_and_background(self):
        for png in [
            fixture("RGB", "white"),
            fixture(),
            fixture(color=(0, 0, 0, 255)),
            fixture(visible=1),
            fixture(visible=9999),
            fixture(visible=99),
        ]:
            with self.assertRaises(ValueError):
                assets.inspect_png(png)

    def test_threshold_is_inclusive(self):
        self.assertEqual(assets.inspect_png(fixture(visible=100)), 99)
        self.assertEqual(assets.inspect_png(fixture(visible=9900)), 1)

    def test_damaged_or_wrong_size(self):
        data = fixture(visible=5000)
        with self.assertRaises(ValueError):
            assets.inspect_png(data, "1024x1024")
        for broken in (data[:60], b"invalid"):
            with self.assertRaises((OSError, SyntaxError, ValueError)):
                assets.inspect_png(broken)

    def test_rejects_invalid_base64_and_missing_images(self):
        client = Mock()
        for rows in (
            None,
            [],
            [None, None],
            [SimpleNamespace(b64_json=None)],
            [SimpleNamespace(b64_json="@@")],
        ):
            client.images.generate.return_value = SimpleNamespace(data=rows)
            with self.assertRaises(ValueError):
                assets.generate(client, "garden-candle")

    def test_catalog_requests(self):
        client = Mock()
        client.images.generate.return_value.data = [SimpleNamespace(b64_json="YWJj")]
        for name, (prompt, size) in ASSETS.items():
            self.assertEqual(assets.generate(client, name), b"abc")
            client.images.generate.assert_called_with(
                model=assets.MODEL,
                prompt=prompt,
                size=size,
                quality="high",
                output_format="png",
                background="transparent",
                n=1,
            )
        self.assertEqual(client.images.generate.call_count, 12)


class GalleryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(chdir(self.root))
        self.enterContext(
            patch.dict(
                os.environ, {"OPENAI_API_KEY": "offline", "RUN_IMAGE_GENERATION": "1"}
            )
        )
        self.client = self.enterContext(patch("assets.OpenAI"))
        self.generate = self.client.return_value.__enter__.return_value.images.generate

    def cli(self, *flags):
        output = io.StringIO()
        with patch.object(sys, "argv", ["assets.py", *flags]), redirect_stdout(output):
            assets.main()
        return Path(output.getvalue().strip())

    def check_gallery(self, page):
        self.assertEqual(page.name, "index.html")
        self.assertEqual(page.parent.parent, self.root)
        source = Sources()
        source.feed(page.read_text(encoding="utf-8"))
        self.assertEqual(set(source.names), {f"{name}.png" for name in ASSETS})
        self.assertEqual(len(source.names), 28)
        self.assertEqual(source.names.count("merchandise-design.png"), 4)
        for name in set(source.names):
            self.assertTrue((page.parent / name).is_file())

    def test_bundled_cli_ignores_old_generation_flag(self):
        page = self.cli()
        self.client.assert_not_called()
        self.check_gallery(page)
        self.assertEqual(page.read_text(encoding="utf-8").count("Bundled ·"), 12)
        for name in ASSETS:
            png = f"{name}.png"
            self.assertEqual(
                (page.parent / png).read_bytes(), (assets.BUNDLED / png).read_bytes()
            )

    def test_live_preview_uses_returned_png(self):
        # Use a small deterministic stub for the one paid response.
        name = "merchandise-design"
        source = assets.BUNDLED / f"{name}.png"
        original = source.read_bytes()
        fresh = fixture(visible=5000)
        self.generate.return_value.data = [
            SimpleNamespace(b64_json=base64.b64encode(fresh).decode())
        ]
        with patch.dict(ASSETS, {name: ("Test pattern", "100x100")}):
            page = self.cli("--generate", name)
        self.check_gallery(page)
        self.generate.assert_called_once()
        self.client.assert_called_once_with(max_retries=0, timeout=180)
        self.assertEqual((page.parent / source.name).read_bytes(), fresh)
        self.assertEqual(source.read_bytes(), original)
        html = page.read_text(encoding="utf-8")
        self.assertIn(f"{assets.MODEL} · 50.0% clear", html)
        self.assertNotIn("merchandise-print-mockups.png", html)
        self.assertEqual(html.count("Bundled ·"), 11)

    def test_failed_generation_does_not_publish_a_fallback(self):
        self.generate.return_value.data = [
            SimpleNamespace(b64_json=base64.b64encode(fixture(visible=5000)).decode())
        ]
        with self.assertRaisesRegex(SystemExit, "Review stopped"):
            self.cli("--generate", "merchandise-design")
        self.generate.assert_called_once()
        self.assertFalse(list(self.root.rglob("index.html")))
        self.assertFalse(list(self.root.rglob("merchandise-design.png")))

    def test_later_failure_preserves_first_result_without_publishing(self):
        fresh = fixture(visible=5000)
        self.generate.side_effect = [
            SimpleNamespace(
                data=[SimpleNamespace(b64_json=base64.b64encode(fresh).decode())]
            ),
            assets.OpenAIError("unavailable"),
        ]
        name = "design-app-icon"
        with (
            patch.dict(ASSETS, {name: ("Test pattern", "100x100")}),
            self.assertRaisesRegex(SystemExit, "Review stopped"),
        ):
            self.cli("--generate", name, "design-sticker")
        self.assertEqual(self.generate.call_count, 2)
        (first,) = self.root.rglob(f"{name}.png")
        self.assertEqual(first.read_bytes(), fresh)
        self.assertFalse(list(self.root.rglob("design-sticker.png")))
        self.assertFalse(list(self.root.rglob("index.html")))

    def test_missing_template_prevents_spending(self):
        with patch.object(assets, "HERE", self.root), self.assertRaises(SystemExit):
            self.cli("--generate", "design-sticker")
        self.client.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_request_failure_does_not_print_service_data(self):
        self.generate.side_effect = assets.OpenAIError("sensitive service data")
        with self.assertRaises(SystemExit) as caught:
            self.cli("--generate", "design-sticker")
        self.assertNotIn("sensitive", str(caught.exception))
        self.assertFalse(list(self.root.rglob("index.html")))

    def test_missing_asset_prevents_spending(self):
        with (
            patch.object(assets, "BUNDLED", self.root),
            self.assertRaisesRegex(SystemExit, "Review stopped"),
        ):
            self.cli("--generate", "garden-candle")
        self.client.assert_not_called()

    def test_names_and_credentials_are_checked_first(self):
        with redirect_stderr(io.StringIO()):
            for flags in [
                ["--gen", "design-app-icon"],
                ["--generate", "../upload"],
                ["--generate", "design-sticker", "design-sticker"],
                ["--generate"],
            ]:
                with self.assertRaises(SystemExit):
                    self.cli(*flags)
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": " "}),
            self.assertRaisesRegex(SystemExit, "OPENAI_API_KEY"),
        ):
            self.cli("--generate", "garden-candle")
        self.client.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
