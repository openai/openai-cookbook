"""Check Python fences in committed Cookbook documents without running examples."""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_models import git, markdown_fences, tracked


def markdown_sections(name, text):
    if Path(name).suffix.lower() != ".ipynb":
        yield "", text
        return
    for number, cell in enumerate(json.loads(text)["cells"], 1):
        if cell["cell_type"] == "markdown":
            yield f"cell {number}, ", "".join(cell["source"])


def strip_margin(line, margin):
    """Remove Markdown columns up to the fence, preserving Python indentation."""
    column = index = 0
    while column < margin and index < len(line) and line[index] in " \t":
        column += 4 - column % 4 if line[index] == "\t" else 1
        index += 1
    # A tab can span the boundary between list padding and Python indentation.
    return " " * max(0, column - margin) + line[index:]


def snippets(name, text):
    for section, markdown in markdown_sections(name, text):
        for start, language, margin, body in markdown_fences(markdown):
            if language in {"python", "py", "python3", "py3"}:
                lines = body.replace("\r\n", "\n").replace("\r", "\n").split("\n")
                yield (
                    f"{section}line {start}",
                    "\n".join(strip_margin(line, margin) for line in lines),
                )


def scan(rules):
    # Lint once, with one module per example so imports and definitions stay local.
    locations = {}
    with TemporaryDirectory() as directory:
        for name in sorted(tracked("HEAD")):
            if Path(name).suffix.lower() not in {".md", ".mdx", ".ipynb"}:
                continue
            # Escape legacy Actions commands even in the middle of a path.
            label = json.dumps(name).replace("#", r"\u0023")
            try:
                text = git("cat-file", "blob", f"HEAD:{name}", stderr=subprocess.PIPE)
            except subprocess.CalledProcessError:
                sys.exit(f"Could not read {label} from HEAD.")
            for location, body in snippets(name, text.removeprefix("\ufeff")):
                filename = f"{len(locations)}.py"
                locations[filename] = f"{label}, {location}"
                (Path(directory) / filename).write_text(body, encoding="utf-8")
        if not locations:
            return 0

        command = [sys.executable, "-I", "-m", "ruff", "check"]
        command.extend(
            ["--isolated", "--no-cache", "--no-respect-gitignore", "--ignore-noqa"]
        )
        command.extend(["--select", rules, "--output-format", "json", directory])
        # The workflow supplies the rules. No document text or paths enter argv.
        result = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
        if result.returncode not in (0, 1):
            result.check_returncode()

    # Documentation may show partial code. Identify the opening fence without
    # echoing the source or treating parser diagnostics as security findings.
    findings = 0
    for issue in json.loads(result.stdout):
        code = issue["code"]
        location = locations[Path(issue["filename"]).name]
        if code != "invalid-syntax":
            findings += 1
        print(f"{code} in {location}")
    print(
        f"Checked {len(locations)} Python fences. Found {findings} security violations."
    )
    return findings


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--select", required=True, help="Comma-separated Ruff security rules"
    )
    sys.exit(bool(scan(parser.parse_args().select)))
