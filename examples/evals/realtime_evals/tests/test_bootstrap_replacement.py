"""Verify forced replacements against a real temporary harness tree."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "skills/bootstrap-realtime-eval/scripts/bootstrap_realtime_eval.py"
)


@pytest.fixture
def bootstrap(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("bootstrap", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    harness_root = tmp_path / "evals"
    monkeypatch.setattr(module, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(module, "HARNESS_ROOT", harness_root)
    target = harness_root / "demo"
    target.mkdir(parents=True)
    (target / "original.txt").write_text("existing", encoding="utf-8")

    def invoke(*extra, harness="run", destination=target):
        monkeypatch.setattr(
            sys,
            "argv",
            [
                str(SCRIPT),
                "--harness",
                harness,
                "--name",
                "demo",
                "--output-dir",
                str(destination),
                "--force",
                *extra,
            ],
        )
        module.main()

    return target, invoke


@pytest.mark.parametrize(
    ("option", "value"),
    [
        ("--tool-mocks-json", "[{}]"),
        ("--tool-mocks-json", '[{"name":" ","output":{}}]'),
        ("--tool-mocks-json", '[{"name":"lookup","output":[]}]'),
        ("--expected-tool-args-json", "[]"),
        ("--expected-tool-args-json", "{"),
    ],
)
def test_bad_arguments_keep_original(bootstrap, option, value):
    target, invoke = bootstrap
    with pytest.raises(ValueError):
        invoke(option, value)
    assert (target / "original.txt").read_text() == "existing"
    assert list(target.parent.iterdir()) == [target]


@pytest.mark.parametrize(
    ("option", "contents"),
    [
        ("--system-prompt-file", None),
        ("--tools-file", "{}"),
        ("--data-path", "bad\n1\n"),
    ],
)
def test_bad_source_files_keep_original(bootstrap, tmp_path, option, contents):
    target, invoke = bootstrap
    source = tmp_path / "input"
    if contents is not None:
        source.write_text(contents, encoding="utf-8")
    with pytest.raises((FileNotFoundError, ValueError)):
        invoke(option, str(source))
    assert (target / "original.txt").read_text() == "existing"
    assert list(target.parent.iterdir()) == [target]


def test_force_cannot_replace_harness_root_or_escape(bootstrap):
    target, invoke = bootstrap
    for directory in (target.parent, target.parent.parent):
        with pytest.raises(ValueError):
            invoke(destination=directory)
    assert (target / "original.txt").read_text() == "existing"


def test_interrupted_install_restores_original(bootstrap, monkeypatch):
    target, invoke = bootstrap
    rename = Path.rename

    def interrupt(path, destination):
        if destination == target and (path / "bootstrap_manifest.json").exists():
            raise OSError("interrupted")
        return rename(path, destination)

    monkeypatch.setattr(Path, "rename", interrupt)
    with pytest.raises(OSError, match="interrupted"):
        invoke()
    assert (target / "original.txt").read_text() == "existing"
    assert list(target.parent.iterdir()) == [target]


@pytest.mark.parametrize("harness", ["crawl", "walk", "run"])
def test_force_can_use_old_inputs_and_publishes_final_paths(bootstrap, harness):
    target, invoke = bootstrap
    invoke("--system-prompt-file", str(target / "original.txt"), harness=harness)

    assert (target / "system_prompt.txt").read_text() == "existing"
    assert not (target / "original.txt").exists()
    manifest = json.loads((target / "bootstrap_manifest.json").read_text())
    assert manifest["eval_dir"] == "evals/demo"
    assert "evals/demo/data/" in json.dumps(manifest["data"])
    assert "evals/demo/results" in (target / "README.md").read_text()
    if harness == "run":
        template = json.loads(
            (target / "data/demo_simulation_template.json").read_text()
        )
        assert template["assistant"]["tools_file"] == "demo/tools.json"
    assert list(target.parent.iterdir()) == [target]
