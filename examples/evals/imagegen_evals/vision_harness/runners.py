from __future__ import annotations

import base64
from contextlib import ExitStack
from typing import Optional

from openai import OpenAI

from .storage import OutputStore
from .types import Artifact, ModelResponse, ModelRun, TestCase


def _mime_for_path(path) -> str:
    suffix = str(path).lower()
    if suffix.endswith(".png"):
        return "image/png"
    if suffix.endswith(".jpg") or suffix.endswith(".jpeg"):
        return "image/jpeg"
    if suffix.endswith(".webp"):
        return "image/webp"
    return "application/octet-stream"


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
        n = int(params.pop("n", 1))

        run_dir = store.run_dir(case.id, run_cfg.label)

        images_response = self.client.images.generate(
            model=model,
            prompt=case.prompt,
            n=n,
            **params,
        )

        return _save_images(images_response, n, store, run_cfg, run_dir)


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

        params = dict(run_cfg.params)
        model = params.pop("model")
        n = int(params.pop("n", 1))

        run_dir = store.run_dir(case.id, run_cfg.label)

        with ExitStack() as stack:
            image_files = []
            for p in case.image_inputs.image_paths:
                f = stack.enter_context(p.open("rb"))
                image_files.append((p.name, f, _mime_for_path(p)))

            mask_file = None
            if case.image_inputs.mask_path:
                mf = stack.enter_context(case.image_inputs.mask_path.open("rb"))
                mask_file = (
                    case.image_inputs.mask_path.name,
                    mf,
                    _mime_for_path(case.image_inputs.mask_path),
                )

            edit_kwargs = dict(
                model=model,
                prompt=case.prompt,
                image=image_files,
                n=n,
                **params,
            )
            if mask_file is not None:
                edit_kwargs["mask"] = mask_file

            images_response = self.client.images.edit(**edit_kwargs)

        return _save_images(images_response, n, store, run_cfg, run_dir)
