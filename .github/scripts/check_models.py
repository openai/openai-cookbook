"""Report known API shutdowns without executing examples or requiring a key."""

import argparse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess

DATES = Path(__file__).resolve().parents[1] / "model-shutdowns.json"
WARNING_DAYS = 30
EXTENSIONS = {".py", ".ipynb", ".md", ".mdx", ".js", ".ts", ".jsx", ".tsx"}
# Match quoted literal defaults. Dynamic values need review by the sample owner.
MODEL = re.compile(
    r"""\b(?:[\w]+_)?model(?:_id|_name)?["']?\s*(?::\s*(?:str(?:ing)?|Optional\[str\])\s*)?[:=]\s*"""
    r"""(?:(?:os\.(?:environ\.get|getenv))\(\s*["'][\w]+["']\s*,\s*)?"""
    r"""["']([\w.-]+)["']""",
    re.IGNORECASE,
)
# Up to three columns of indentation are allowed relative to the containing list item.
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
LIST_ITEM = re.compile(r" {0,3}([-+*]|[0-9]{1,9}[.)])( +|$)")
BLOCK_START = re.compile(r" {0,3}(?:#{1,6}(?: |$)|>|([*_-])(?: *\1){2,}$)")


def markdown_blocks(text):
    """Yield closed fences, counting indentation relative to ordinary list items."""
    margins = [0]
    opening = None
    body = []
    paragraph = empty_item = False
    for line in text.splitlines(keepends=True):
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
            elif not empty_item:
                paragraph = not (
                    expanded.startswith("    ", margins[-1])
                    or BLOCK_START.match(expanded, margins[-1])
                )
        elif match and match[1].startswith(opening) and not match[2].strip():
            yield "".join(body)
            opening = None
            body.clear()
        else:
            body.append(line)


def code_blocks(suffix, text):
    if suffix in (".md", ".mdx"):
        yield from markdown_blocks(text)
    elif suffix == ".ipynb":
        for cell in json.loads(text)["cells"]:
            source = "".join(cell["source"]).replace("\r\n", "\n")
            if cell["cell_type"] == "code":
                yield source
            elif cell["cell_type"] == "markdown":
                yield from code_blocks(".md", source)
    else:
        yield text


def counts(suffix, text, shutdowns, today):
    return Counter(
        model
        for code in code_blocks(suffix, text)
        for model in map(str.lower, MODEL.findall(code))
        if model in shutdowns and shutdowns[model] <= today
    )


def git(*args):
    return subprocess.check_output(["git", *args]).decode("utf-8", errors="surrogateescape")


def tracked(rev):
    names = git("ls-tree", "-rz", "--name-only", rev, "--", "examples", "articles")
    return {name for name in names.split("\0") if Path(name).suffix.lower() in EXTENSIONS}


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
        suffix = path.suffix.lower()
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
