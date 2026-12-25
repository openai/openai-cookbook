"""Report known API shutdowns without executing examples or requiring a key."""

import argparse
import json
import os
import re
import subprocess
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

DATES = Path(__file__).resolve().parents[1] / "model-shutdowns.json"
WARNING_DAYS = 30
ENV_EXAMPLE = ".env.example"
EXTENSIONS = {".py", ".ipynb", ".md", ".mdx", ".js", ".ts", ".jsx", ".tsx", ENV_EXAMPLE}
MODEL_KEY = r"(?:\w+_)?model(?:_id|_name)?"
# Match quoted literal defaults. Dynamic values need review by the sample owner.
MODEL = re.compile(
    rf"""\b{MODEL_KEY}["']?\s*(?::\s*(?:str(?:ing)?|Optional\[str\])\s*)?[:=]\s*"""
    r"""(?:(?:os\.(?:environ\.get|getenv))\(\s*["'][\w]+["']\s*,\s*)?"""
    r"""["']([\w.-]+)["']""",
    re.IGNORECASE,
)
ENV_FALLBACK = re.compile(
    rf"""\bos\.(?:environ\.get|getenv)\(\s*(?:key\s*=\s*)?["']{MODEL_KEY}["']\s*,\s*"""
    r"""(?:default\s*=\s*)?["']([\w.-]+)["']\s*(?:,\s*)?\)""",
    re.IGNORECASE,
)
ENV_SETTING = re.compile(
    rf"""\s*(?:export\s+)?{MODEL_KEY}\s*=\s*"""
    r"""(?:(["'])([\w.-]+)\1|([\w.-]+)(?=\s|$))\s*(?:#.*)?""",
    re.IGNORECASE,
)
# Up to three columns of indentation are allowed relative to the containing list item.
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
LIST_ITEM = re.compile(r" {0,3}([-+*]|[0-9]{1,9}[.)])( +|$)")
BLOCK_START = re.compile(r" {0,3}(?:#{1,6}(?: |$)|>|([*_-])(?: *\1){2,}$)")


def markdown_fences(text):
    """Yield the opening line, language, indentation and raw body of each closed fence."""
    margins = [0]
    opening = None
    body = []
    paragraph = empty_item = False
    for number, line in enumerate(text.splitlines(keepends=True), 1):
        # Tabs span four-column stops in Markdown. Preserve them in the actual code.
        expanded = line.expandtabs(4).rstrip(" \r\n")
        if not expanded:
            if opening:
                body.append(line)
            elif empty_item:
                margins.pop()
            paragraph = empty_item = False
            continue

        empty_item = False
        if margins[-1]:
            indent = len(expanded) - len(expanded.lstrip(" "))
            # A list paragraph may wrap onto an unindented line of prose.
            if (
                paragraph and indent < margins[-1]
                and not FENCE.match(expanded, indent)
                and not LIST_ITEM.match(expanded, indent)
                and not BLOCK_START.match(expanded, indent)
            ):
                continue
            while indent < margins[-1]:
                margins.pop()
                paragraph = False
                # Leaving a list also ends any unclosed fence in that item.
                opening = None
                body.clear()
        if opening is None:
            # A thematic break such as "- - -" is not a series of nested items.
            if BLOCK_START.match(expanded, margins[-1]):
                paragraph = False
                continue
            while item := LIST_ITEM.match(expanded, margins[-1]):
                # Only a nonempty bullet or a list starting at one interrupts prose.
                if paragraph and (not item[2] or item[1] not in ("-", "+", "*", "1.", "1)")):
                    break
                # Empty markers and indented code use one column of list padding.
                padding = len(item[2])
                margins.append(item.end() if 1 <= padding <= 4 else item.start(2) + 1)
                empty_item = not padding
                paragraph = False

        match = FENCE.match(expanded, margins[-1])
        paragraph = False
        if opening is None:
            # Backtick fences cannot contain a backtick in the info string.
            if match and not (match[1][0] == "`" and "`" in match[2]):
                opening = match[1]
                start = number
                language = match[2].strip().partition(" ")[0].lower()
                margin = match.start(1)
            elif not empty_item:
                paragraph = not (
                    expanded.startswith("    ", margins[-1])
                    or BLOCK_START.match(expanded, margins[-1])
                )
        elif match and match[1].startswith(opening) and not match[2].strip():
            yield start, language, margin, "".join(body)
            opening = None
            body.clear()
        else:
            body.append(line)


def code_blocks(suffix, text):
    if suffix in (".md", ".mdx"):
        for _, _, _, body in markdown_fences(text):
            yield body
    elif suffix == ".ipynb":
        for cell in json.loads(text)["cells"]:
            source = "".join(cell["source"]).replace("\r\n", "\n")
            if cell["cell_type"] == "code":
                yield source
            elif cell["cell_type"] == "markdown":
                yield from code_blocks(".md", source)
    else:
        yield text


def model_ids(suffix, text):
    if suffix == ENV_EXAMPLE:
        for line in text.splitlines():
            if match := ENV_SETTING.fullmatch(line):
                yield match[2] or match[3]
        return
    for code in code_blocks(suffix, text):
        # A model assignment may also be an environment lookup. Count its literal once.
        matches = {
            m.span(1): m[1] for pattern in (MODEL, ENV_FALLBACK) for m in pattern.finditer(code)
        }
        yield from matches.values()


def counts(suffix, text, shutdowns, today):
    return Counter(
        model
        for model in map(str.lower, model_ids(suffix, text))
        if model in shutdowns and shutdowns[model] <= today
    )


def git(*args, stderr=None):
    return subprocess.check_output(["git", *args], stderr=stderr).decode(
        "utf-8", errors="surrogateescape"
    )


def file_type(path):
    return ENV_EXAMPLE if path.name == ENV_EXAMPLE else path.suffix.lower()


def tracked(rev):
    names = git("ls-tree", "-rz", "--name-only", rev, "--", "examples", "articles")
    return {name for name in names.split("\0") if file_type(Path(name)) in EXTENSIONS}


def scan(changed, today):
    dates = json.loads(DATES.read_text(encoding="utf-8"))
    shutdowns = {model: date.fromisoformat(day) for model, day in dates.items()}
    cutoff = today + timedelta(days=WARNING_DAYS)
    files = tracked("HEAD")
    if changed:
        # GitHub checks out a PR merge commit. Its first parent is the target.
        previous = tracked("HEAD^1")
        files &= set(git("diff", "--no-renames", "--name-only", "-z", "HEAD^1", "HEAD").split("\0"))
    total = 0
    for name in sorted(files):
        path = Path(name)
        if path.is_symlink():
            continue
        suffix = file_type(path)
        found = counts(suffix, path.read_text(encoding="utf-8", errors="replace"), shutdowns, cutoff)
        if changed and found and name in previous:
            found -= counts(suffix, git("show", f"HEAD^1:{name}"), shutdowns, cutoff)
        for model, count in sorted(found.items()):
            if shutdowns[model] > today:
                message = (
                    f"Model {model} shuts down on {shutdowns[model]} UTC. "
                    f"Check {json.dumps(name)} ({count})."
                )
                if os.environ.get("GITHUB_ACTIONS") == "true":
                    # JSON quoting escapes line breaks. Protect literal percent escapes too.
                    print("::warning::" + message.replace("%", "%25"))
                else:
                    print("Warning: " + message)
                continue
            print(f"File {json.dumps(name)} references {model} ({count}), shutdown {shutdowns[model]}")
            total += count
    return total


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--changed", action="store_true", help="Fail on increased counts vs HEAD^1")
    changed = parser.parse_args().changed
    total = scan(changed, datetime.now(timezone.utc).date())
    label = "additional" if changed else "total"
    print(f"Found {total} {label} retired model references.")
    raise SystemExit(1 if changed and total else 0)
