"""Exercise both CLIs with synthetic service replies and real file I/O."""

import base64
import csv
import io
import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from editing_harness import run_imagegen_evals as editing
from generation_harness import run_imagegen_evals as generation
from shared.reporting import save_results
from vision_harness.evaluate import evaluate
from vision_harness.graders import LLMajRubricGrader, rubric_scores
from vision_harness.io import image_to_data_url
from vision_harness.runners import ImageEditRunner, ImageGenerationRunner
from vision_harness.storage import OutputStore
from vision_harness.types import Artifact, ImageInputs, ModelResponse, ModelRun, Score
from vision_harness.types import TestCase as ImageCase

IMAGE_MODEL = "gpt-image-2.6-sunburst"
PNG = b"\x89PNG\r\n\x1a\n"


class ImageEvalsTest(unittest.TestCase):
    def setUp(self):
        self.output = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"OPENAI_API_KEY": "offline-test"}))
        self.enterContext(patch("sys.stdout", new_callable=io.StringIO))
        self.enterContext(patch("sys.stderr", new_callable=io.StringIO))
        self.client = self.enterContext(
            patch("vision_harness.runners.OpenAI")
        ).return_value
        self.enterContext(
            patch("vision_harness.graders.OpenAI", return_value=self.client)
        )
        self.enterContext(patch.object(generation, "OpenAI", return_value=self.client))
        self.client.images.generate.side_effect = self.images
        self.client.images.edit.side_effect = self.images
        self.client.responses.create.side_effect = self.answer

    def image_runners(self, reference):
        yield (
            ImageCase("gen", "image_generation", "create", "check"),
            ImageGenerationRunner(self.client),
            self.client.images.generate,
        )
        yield (
            ImageCase(
                "edit", "image_editing", "edit", "check", ImageInputs([reference])
            ),
            ImageEditRunner(self.client),
            self.client.images.edit,
        )

    def test_runners_reject_invalid_counts_before_io(self):
        store = OutputStore(self.output / "artifacts")
        invalid = (True, False, 1.0, 1.5, None, b"2", -1, 0, 11, "", "0", "1.5", "²")
        for case, runner, api in self.image_runners(self.output / "missing.png"):
            for value in invalid:
                with self.subTest(task=case.task_type, n=value):
                    run = ModelRun(
                        "run", case.task_type, {"model": "unused", "n": value}
                    )
                    with self.assertRaisesRegex(ValueError, "n must be an integer"):
                        runner.run(case, run, store)
            for params in (
                {"extra_body": {"n": 3}},
                {"n": 1, "extra_body": {"n": 0}},
                {"extra_body": []},
            ):
                with self.subTest(task=case.task_type, params=params):
                    run = ModelRun("run", case.task_type, {"model": "unused", **params})
                    with self.assertRaisesRegex(ValueError, "extra_body"):
                        runner.run(case, run, store)
            with self.subTest(task=case.task_type):
                api.assert_not_called()
                self.assertFalse(store.root.exists())

    def test_runners_send_integer_counts_without_changing_run_params(self):
        reference = self.output / "reference.png"
        reference.write_bytes(PNG)
        store = OutputStore(self.output / "artifacts")
        for case, runner, api in self.image_runners(reference):
            for params, expected in (
                ({}, 1),
                ({"n": 4}, 4),
                ({"n": " 02 "}, 2),
                ({"n": "+2"}, 2),
                ({"n": "1_0"}, 10),
            ):
                with self.subTest(task=case.task_type, params=params):
                    api.reset_mock()
                    config = {
                        "model": "gpt-image-2.6-sunburst",
                        "extra_body": {"user": "test"},
                        **params,
                    }
                    run = ModelRun("run", case.task_type, config.copy())
                    result = runner.run(case, run, store)
                    api.assert_called_once()
                    sent = api.call_args.kwargs
                    self.assertIs(type(sent["n"]), int)
                    self.assertEqual(sent["n"], expected)
                    self.assertEqual(sent["extra_body"], {"user": "test"})
                    self.assertEqual(len(result.artifacts), expected)
                    self.assertEqual(run.params, config)

    def test_evaluate_checks_all_selected_counts_before_the_first_request(self):
        case = ImageCase("gen", "image_generation", "create", "check")
        valid = ModelRun("first", case.task_type, {"model": "gpt-image-2.6-sunburst"})
        store = OutputStore(self.output / "artifacts")
        for params in ({"n": 1.5}, {"extra_body": {"n": 3}}):
            with self.subTest(params=params):
                invalid = ModelRun(
                    "last", case.task_type, {"model": "unused", **params}
                )
                with self.assertRaises(ValueError):
                    evaluate(
                        cases=[case],
                        model_runs=[valid, invalid],
                        graders=[],
                        output_store=store,
                    )
                self.assertFalse(self.client.mock_calls)
                self.assertFalse(store.root.exists())

        unused = ModelRun("unused", "image_editing", {"model": "unused", "n": 0})
        rows = evaluate(
            cases=[case], model_runs=[valid, unused], graders=[], output_store=store
        )
        self.assertEqual(len(rows), 1)
        self.client.images.generate.assert_called_once()

    def test_rejects_unsupported_edit_inputs_before_opening_files_or_paying(self):
        first = self.output / "missing.png"
        for inputs in (
            ImageInputs([first, self.output / "second.bmp"]),
            ImageInputs([first], mask_path=self.output / "mask"),
        ):
            with self.subTest(inputs=inputs):
                case = ImageCase("test", "image_editing", "edit", "check", inputs)
                run = ModelRun("edit", "image_editing", {"model": "unused"})
                with self.assertRaisesRegex(ValueError, "Unsupported image extension"):
                    ImageEditRunner(self.client).run(
                        case, run, OutputStore(self.output)
                    )
                self.client.images.edit.assert_not_called()

    def test_edit_uploads_and_grading_agree_on_mime_types(self):
        paths = [self.output / name for name in ("a.JpG", "b.jpeg", "c.WEBP", "d.PnG")]
        for path in paths:
            path.write_bytes(b"fixture")
        inputs = ImageInputs(paths[:-1], mask_path=paths[-1])
        case = ImageCase("test", "image_editing", "edit", "check", inputs)
        run = ModelRun("edit", "image_editing", {"model": IMAGE_MODEL})
        ImageEditRunner(self.client).run(case, run, OutputStore(self.output))
        kwargs = self.client.images.edit.call_args.kwargs
        uploads = [*kwargs["image"], kwargs["mask"]]
        expected = ["image/jpeg", "image/jpeg", "image/webp", "image/png"]
        self.assertEqual([upload[2] for upload in uploads], expected)
        for path, mime in zip(paths, expected, strict=True):
            self.assertTrue(image_to_data_url(path).startswith(f"data:{mime};base64,"))

    def images(self, *, n, model, **kwargs):
        self.assertEqual(model, IMAGE_MODEL)
        return SimpleNamespace(
            data=[
                SimpleNamespace(b64_json=base64.b64encode(PNG + bytes([i])).decode())
                for i in range(n)
            ]
        )

    def answer(self, *, input, store, model, text=None, **kwargs):
        self.assertFalse(store)
        self.assertEqual(model, "gpt-6.1-terra")
        if text is None:
            output = "\n".join(generation.REQUIRED_TEXT)
        else:
            self.assertTrue(text["format"]["strict"])
            schema = text["format"]["schema"]
            self.assertEqual(set(schema["properties"]), set(schema["required"]))
            scores = {
                key: True if spec["type"] == "boolean" else 4
                for key, spec in schema["properties"].items()
            }
            scores["reason"] = "Example evidence"
            output = json.dumps(scores)
        return SimpleNamespace(status="completed", output_text=output)

    def run_example(self, module, *args):
        with patch.object(
            sys,
            "argv",
            ["run_imagegen_evals.py", "--results-dir", str(self.output), *args],
        ):
            module.main()

    def test_save_results_preserves_fields_first_seen_in_later_rows(self):
        rows = [
            {"id": "first"},
            {
                "id": "second",
                "scores": {"passed": True, "quality": 0},
                "artifact_paths": ["a,b.png"],
            },
            {"id": "third", "scores": {"quality": 4}, "details": {"count": 2}},
        ]
        save_results(self.output, rows)
        self.assertEqual(json.loads((self.output / "results.json").read_text()), rows)
        with (self.output / "results.csv").open(newline="", encoding="utf-8") as report:
            reader = csv.DictReader(report)
            self.assertEqual(
                reader.fieldnames, ["id", "scores", "artifact_paths", "details"]
            )
            csv_rows = list(reader)
        self.assertEqual([row["id"] for row in csv_rows], [row["id"] for row in rows])
        first, second, third = csv_rows
        self.assertEqual(first["scores"], "")
        self.assertEqual(first["artifact_paths"], "")
        self.assertEqual(first["details"], "")
        self.assertEqual(second["details"], "")
        self.assertEqual(json.loads(second["scores"]), rows[1]["scores"])
        self.assertEqual(
            json.loads(second["artifact_paths"]), rows[1]["artifact_paths"]
        )
        self.assertEqual(json.loads(third["scores"]), rows[2]["scores"])
        self.assertEqual(third["artifact_paths"], "")
        self.assertEqual(json.loads(third["details"]), rows[2]["details"])

        summary = json.loads((self.output / "summary.json").read_text())
        self.assertEqual(summary["total_examples"], 3)
        self.assertEqual(summary["passed_pass_rate"], 1.0)
        self.assertEqual(summary["quality_avg"], 2.0)

    def results(self, count):
        (folder,) = self.output.iterdir()
        rows = json.loads((folder / "results.json").read_text())
        summary = json.loads((folder / "summary.json").read_text())
        self.assertEqual(len(rows), count)
        self.assertEqual(summary["total_examples"], count)
        self.assertEqual(summary["verdict_counts"], {"PASS": count})
        with (folder / "results.csv").open(newline="", encoding="utf-8") as report:
            csv_rows = list(csv.DictReader(report))
        self.assertEqual(len(csv_rows), count)
        self.assertEqual(
            [json.loads(row["scores"]) for row in csv_rows],
            [row["scores"] for row in rows],
        )
        images = [Path(row["artifact_paths"][0]) for row in rows]
        self.assertEqual(len(set(images)), count)
        self.assertEqual(set(images), set((folder / "artifacts").glob("*.png")))
        return rows

    def test_score_keys_must_be_unique_per_image(self):
        first = Score("quality", False, "Missing logo")
        second = Score("quality", True, "Logo present")
        layout = Score("layout", 4, "Centered")
        case = ImageCase("logo", "image_generation", "Draw a logo.", "Check the logo.")
        run = ModelRun("logo", case.task_type, {"model": IMAGE_MODEL, "n": 2})

        def grader(key, scores):
            return SimpleNamespace(key=key, grade=lambda response, case: scores)

        def grade_images(graders):
            return evaluate(
                cases=[case],
                model_runs=[run],
                graders=graders,
                output_store=OutputStore(self.output),
            )

        collisions = {
            "within a list": [grader("logo", [first, layout, second])],
            "two single scores": [grader("logo", first), grader("design", second)],
            "single score and list": [
                grader("logo", first),
                grader("design", [layout, second]),
            ],
        }
        for scenario, graders in collisions.items():
            with (
                self.subTest(scenario=scenario),
                self.assertRaisesRegex(ValueError, "Duplicate score key: quality"),
            ):
                grade_images(graders)

        rows = grade_images([grader("logo", first), grader("design", [layout])])
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(row["scores"], {"quality": False, "layout": 4})
            self.assertEqual(
                row["reasons"], {"quality": "Missing logo", "layout": "Centered"}
            )

    def test_grades_each_generation_and_transcribes_each_flyer(self):
        self.run_example(generation, "--live", "--num-images", "2", "--run-ocr")
        rows = self.results(4)
        self.assertEqual(self.client.images.generate.call_count, 2)
        calls = self.client.responses.create.call_args_list
        self.assertEqual(len(calls), 6)
        for row, call in zip(rows, calls[:4], strict=True):
            url = call.kwargs["input"][-1]["content"][-1]["image_url"]
            self.assertEqual(
                base64.b64decode(url.split(",")[1]),
                Path(row["artifact_paths"][0]).read_bytes(),
            )
        for row in rows[2:]:
            self.assertTrue(row["scores"]["text_rendering_ocr"])
        self.assertNotEqual(rows[0]["artifact_paths"], rows[1]["artifact_paths"])

    def test_references_then_edit_in_each_judge_call(self):
        self.run_example(editing, "--live", "--num-images", "2")
        rows = self.results(4)
        self.assertEqual(self.client.images.edit.call_count, 2)
        for row, call in zip(
            rows, self.client.responses.create.call_args_list, strict=True
        ):
            content = call.kwargs["input"][-1]["content"]
            inputs = [
                base64.b64decode(item["image_url"].split(",")[1])
                for item in content[1:]
            ]
            names = (
                ["logo_generation_1.png"]
                if row["test_id"] == "logo_year_edit"
                else ["base_woman.png", "jacket.png"]
            )
            originals = [
                (editing.ROOT_DIR.parents[2] / "images" / name).read_bytes()
                for name in names
            ]
            self.assertEqual(
                inputs, [*originals, Path(row["artifact_paths"][0]).read_bytes()]
            )

    def test_preflight_checks_all_and_only_selected_inputs(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        images = root / "images"
        images.mkdir()
        for name in ("base_woman.png", "jacket.png"):
            (images / name).write_bytes(PNG)
        with patch.object(editing, "ROOT_DIR", root / "examples/evals/imagegen_evals"):
            with self.assertRaisesRegex(ValueError, "logo_generation_1"):
                self.run_example(editing, "--live", "--run-name", "missing")
            self.assertFalse(self.client.mock_calls)
            self.run_example(
                editing,
                "--live",
                "--run-name",
                "only-jacket",
                "--cases",
                "vto_jacket_tryon",
            )
            self.client.images.edit.assert_called_once()

    def test_both_runners_honor_the_store_directory(self):
        def choose_directory(store, test_id, model_label):
            folder = store.root / test_id
            folder.mkdir(parents=True)
            return folder

        with patch.object(OutputStore, "run_dir", choose_directory):
            for module, name in [
                (generation, "ui_checkout_mockup"),
                (editing, "logo_year_edit"),
            ]:
                self.run_example(module, "--live", "--cases", name, "--run-name", name)
                folder = self.output / name / "artifacts" / name
                self.assertEqual(len(list(folder.glob("*.png"))), 1)

    def test_single_case_and_no_overwrite(self):
        self.run_example(
            editing, "--live", "--cases", "logo_year_edit", "--run-name", "check"
        )
        self.assertEqual(self.results(1)[0]["test_id"], "logo_year_edit")
        with self.assertRaises(SystemExit):
            self.run_example(editing, "--live", "--run-name", "check")
        self.client.images.edit.assert_called_once()

    def test_rejects_invalid_requests_before_any_api_call(self):
        for args in (
            [],
            ["--li"],
            ["--live", "--cases", ""],
            ["--live", "--cases", "ui_checkout_mockup,typo"],
            ["--live", "--cases", "ui_checkout_mockup", "--run-ocr"],
            ["--live", "--num-images", "0"],
            ["--live", "--num-images", "11"],
            ["--live", "--run-name", "../escape"],
        ):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                self.run_example(generation, *args)
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": ""}),
            self.assertRaises(SystemExit),
        ):
            self.run_example(editing, "--live")
        self.assertFalse(self.client.mock_calls)
        self.assertFalse(list(self.output.iterdir()))

    def test_missing_or_invalid_image_never_graded(self):
        self.client.images.generate.side_effect = None
        for index, data in enumerate(
            [[], [SimpleNamespace(b64_json=None)], [SimpleNamespace(b64_json="YWJj")]]
        ):
            self.client.images.generate.return_value = SimpleNamespace(data=data)
            with self.assertRaises(ValueError):
                self.run_example(generation, "--live", "--run-name", str(index))
        self.client.responses.create.assert_not_called()
        self.assertFalse(list(self.output.rglob("summary.json")))

    def test_incomplete_judge_stops_the_report(self):
        self.client.responses.create.side_effect = None
        self.client.responses.create.return_value = SimpleNamespace(
            status="incomplete", output_text="{}"
        )
        with self.assertRaisesRegex(ValueError, "complete score"):
            self.run_example(editing, "--live")
        self.assertFalse(list(self.output.rglob("results.json")))

    def test_missing_and_wrong_type_metrics_cannot_pass(self):
        self.client.responses.create.side_effect = None
        for i, data in enumerate(
            [
                {"reason": "Incomplete"},
                {
                    "reason": "Wrong type",
                    "facial_similarity": True,
                    "outfit_fidelity": 5,
                    "body_shape_preservation": 5,
                },
            ]
        ):
            self.client.responses.create.return_value = SimpleNamespace(
                status="completed", output_text=json.dumps(data)
            )
            with self.assertRaises(ValueError):
                self.run_example(editing, "--live", "--run-name", str(i))
        self.assertFalse(list(self.output.rglob("results.json")))

    def test_nullable_schema_reaches_the_custom_parser(self):
        self.client.responses.create.side_effect = None
        self.client.responses.create.return_value = SimpleNamespace(
            status="completed", output_text='{"pass":true,"note":null}'
        )
        grader = LLMajRubricGrader(
            key="custom",
            system_prompt="Check the image.",
            content_builder=generation.build_generation_judge_content,
            json_schema={
                "type": "object",
                "properties": {
                    "pass": {"type": "boolean"},
                    "note": {"type": ["string", "null"]},
                },
                "required": ["pass", "note"],
                "additionalProperties": False,
            },
            result_parser=lambda data, key: Score(
                key, data["pass"], data["note"] or "No note"
            ),
        )
        image = self.output / "image.png"
        image.write_bytes(PNG)
        score = grader.grade(
            ModelResponse([Artifact("image", image)]),
            ImageCase(
                "custom", "image_generation", "Create a flyer.", "Check the copy."
            ),
        )
        self.assertEqual(score, Score("custom", True, "No note"))

    def test_verdict_requires_every_check(self):
        for metric, threshold, expected in [
            (3, 3, "PASS"),
            (3, 4, "FAIL"),
            (False, 3, "FAIL"),
            (2, 3, "FAIL"),
        ]:
            scores = rubric_scores(
                {"metric": metric, "other": 5, "reason": "Evidence"},
                "case",
                threshold=threshold,
            )
            self.assertEqual(scores[-1].value, expected)
        with self.assertRaises(ValueError):
            rubric_scores({"metric": 6, "reason": "Evidence"}, "case", threshold=3)

    def test_flyer_copy_must_match_including_duplicates_and_punctuation(self):
        lines = list(generation.REQUIRED_TEXT)
        self.assertTrue(generation.COFFEE_PROMPT.endswith("\n".join(lines)))
        for actual in [
            lines[1:],
            lines + [lines[0]],
            lines + ["extra"],
            [line.replace("-", "–") for line in lines],
        ]:
            row = {
                "artifact_paths": ["unused"],
                "scores": {"verdict": "PASS", "text_rendering": True},
                "reasons": {"verdict": "OK"},
            }
            with patch.object(
                generation, "extract_text_from_flyer", return_value=actual
            ):
                generation.add_ocr_text_check(row, "test")
            self.assertFalse(row["scores"]["text_rendering_ocr"])
            self.assertEqual(row["scores"]["verdict"], "FAIL")


if __name__ == "__main__":
    unittest.main()
