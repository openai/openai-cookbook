"""Offline tests for the product review notebook's image inputs."""

import base64
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from display_helpers import image_url


class ImageUrlTests(unittest.TestCase):
    def test_uses_image_content_and_preserves_bytes(self):
        for filename, image_format, mime_type in (
            ("reference.png", "PNG", "image/png"),
            ("listing.jpg", "JPEG", "image/jpeg"),
            ("campaign.png", "JPEG", "image/jpeg"),
        ):
            with self.subTest(filename=filename), TemporaryDirectory() as tmp:
                path = Path(tmp) / filename
                Image.new("RGB", (2, 1)).save(path, format=image_format)
                original = path.read_bytes()

                header, encoded = image_url(path).split(",", 1)
                self.assertEqual(header, f"data:{mime_type};base64")
                self.assertEqual(base64.b64decode(encoded, validate=True), original)

    def test_rejects_unsupported_format(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "listing.png"
            Image.new("RGB", (2, 1)).save(path, format="BMP")
            with self.assertRaisesRegex(ValueError, "PNG or JPEG"):
                image_url(path)
