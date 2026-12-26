from __future__ import annotations

import base64
from collections.abc import Mapping
from contextlib import ExitStack
from typing import Optional

from openai import OpenAI

from .io import image_mime_type
from .storage import OutputStore
from .types import Artifact, ModelResponse, ModelRun, TestCase

IMAGE_COUNTS = range(1, 11)


def validate_image_count(params: Mapping[str, object]) -> int:
    """Use the CLI's count limits and integer syntax for programmatic runs."""
    # The SDK merges extra_body after the named arguments.
    extra_body = params.get("extra_body")
    if extra_body is not None:
        if not isinstance(extra_body, Mapping):
            raise ValueError("extra_body must be a mapping.")
        if "n" in extra_body:
            raise ValueError("Move extra_body.n to the top-level n parameter.")

    value = params.get("n", 1)
    message = "n must be an integer from 1 to 10."
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(message)
    try:
        count = int(value, 10) if isinstance(value, str) else int(value)
    except ValueError:
        raise ValueError(message) from None
    if count not in IMAGE_COUNTS:
        raise ValueError(message)
    return count


def _save_images(response, expected, store, run_cfg, run_dir):
    items = response.data or []
    if len(items) != expected or not all(item.b64_json for item in items):
        raise ValueError(f"Expected {expected} complete images.")
    artifacts = []
    for idx, item in enumerate(items):
        png = base64.b64decode(item.b64_json, validate=True)
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Expected PNG image data.")
        path = store.save_png(run_dir, store.new_basename(run_cfg.label), idx, png)
        artifacts.append(Artifact(kind="image", path=path))
    return ModelResponse(
        artifacts=artifacts,
        raw={"model": run_cfg.params["model"], "params": run_cfg.params},
    )


class ImageGenerationRunner:
    """Text-to-image runner."""

    def __init__(self, client: Optional[OpenAI] = None):
        self.client = client or OpenAI()

    def run(
        self, case: TestCase, run_cfg: ModelRun, store: OutputStore
    ) -> ModelResponse:
        if case.task_type != "image_generation" or run_cfg.task_type != case.task_type:
            raise ValueError("Expected an image generation case and run.")

        params = dict(run_cfg.params)
        model = params.pop("model")
        params["n"] = validate_image_count(params)

        run_dir = store.run_dir(case.id, run_cfg.label)

        images_response = self.client.images.generate(
            model=model,
            prompt=case.prompt,
            **params,
        )

        return _save_images(images_response, params["n"], store, run_cfg, run_dir)


class ImageEditRunner:
    """Image editing runner (reference image(s) + optional mask)."""

    def __init__(self, client: Optional[OpenAI] = None):
        self.client = client or OpenAI()

    def run(
        self, case: TestCase, run_cfg: ModelRun, store: OutputStore
    ) -> ModelResponse:
        if case.task_type != "image_editing" or run_cfg.task_type != case.task_type:
            raise ValueError("Expected an image editing case and run.")
        if not case.image_inputs or not case.image_inputs.image_paths:
            raise ValueError("Image edits need a reference.")

        references = [(p, image_mime_type(p)) for p in case.image_inputs.image_paths]
        mask = case.image_inputs.mask_path
        mask_mime = image_mime_type(mask) if mask else None

        params = dict(run_cfg.params)
        model = params.pop("model")
        params["n"] = validate_image_count(params)

        run_dir = store.run_dir(case.id, run_cfg.label)

        with ExitStack() as stack:
            image_files = []
            for p, mime in references:
                f = stack.enter_context(p.open("rb"))
                image_files.append((p.name, f, mime))

            mask_file = None
            if mask:
                mask_file = (mask.name, stack.enter_context(mask.open("rb")), mask_mime)

            edit_kwargs = dict(
                model=model,
                prompt=case.prompt,
                image=image_files,
                **params,
            )
            if mask_file is not None:
                edit_kwargs["mask"] = mask_file

            images_response = self.client.images.edit(**edit_kwargs)

        return _save_images(images_response, params["n"], store, run_cfg, run_dir)
