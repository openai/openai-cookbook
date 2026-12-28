"""Report known API shutdowns without executing examples or requiring a key."""

import argparse
import ast
import json
import os
import re
import subprocess
import tomllib
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

DATES = Path(__file__).resolve().parents[1] / "model-shutdowns.json"
WARNING_DAYS = 30
ENV_EXAMPLE = ".env.example"
JAVASCRIPT = {".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx"}
EXTENSIONS = JAVASCRIPT | {
    ".py",
    ".ipynb",
    ".md",
    ".mdx",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ENV_EXAMPLE,
}
# Scan configuration, excluding arbitrary JSON data, logs and recorded results.
CONFIG_JSON = re.compile(r"(?:^|[._-])(?:config|settings|example|sim)(?:[._-]|$)", re.I)
# Exact API paths and SDK resources from https://developers.openai.com/api/docs/deprecations
API_SHUTDOWNS = {
    "/v1/assistants": "2026-08-26",
    "/v1/threads": "2026-08-26",
    "/v1/videos": "2026-09-24",
    "/v1/prompts": "2026-11-30",
    "/v1/evals": "2026-11-30",
    "/v1/fine_tuning/jobs": "2026-12-15",
    "/v1/fine_tuning/checkpoints": "2026-12-15",
    "/v1/fine_tuning/alpha/graders": "2026-12-15",
    "/v1/fine_tuning/model_limits": "2026-12-15",
    "/v1/audio/translations": "2027-02-26",
}
REST_PATH = re.compile(
    r"""(?:^|[\s"'`])(?:https://api\.openai\.com)?("""
    + "|".join(map(re.escape, API_SHUTDOWNS))
    + r""")(?=[/?#\s"'`]|$)"""
)
SDK_CALL = re.compile(
    r"\b(?:\w+_)?(?:client|openai)\.(?:beta\.)?"
    r"("
    + "|".join(re.escape(path[4:].replace("/", ".")) for path in API_SHUTDOWNS)
    + r")(?:\.\w+)+\s*\("
)
MODEL_KEY = r"(?:\w+_)?model(?:_id|_name)?"
# Match quoted literal defaults. Dynamic values need review by the sample owner.
MODEL = re.compile(
    rf"""\b{MODEL_KEY}["']?\s*(?::\s*(?:str(?:ing)?|Optional\[str\])\s*)?[:=]\s*"""
    r"""(?:(?:os\.(?:environ\.get|getenv))\(\s*["'][\w]+["']\s*,\s*)?"""
    r"""["']([\w.-]+)["'](?!\s*\+)""",
    re.IGNORECASE,
)
ENV_FALLBACK = re.compile(
    rf"""\bos\.(?:environ\.get|getenv)\(\s*(?:key\s*=\s*)?["']{MODEL_KEY}["']\s*,\s*"""
    r"""(?:default\s*=\s*)?["']([\w.-]+)["']\s*(?:,\s*)?\)""",
    re.IGNORECASE,
)
JS_FALLBACK = re.compile(
    rf"""\benv\.{MODEL_KEY}\s*(?:\?\?|\|\|)\s*["']([\w.-]+)["'](?!\s*\+)""",
    re.IGNORECASE,
)
MODEL_PATH = re.compile(
    rf"""\b{MODEL_KEY}["']?\s*[:=]\s*["'`](?:https://api\.openai\.com)?/v1/""",
    re.IGNORECASE,
)
JS_TOKEN = re.compile(
    r""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|//[^\n]*|/\*.*?(?:\*/|\Z)""",
    re.DOTALL,
)
YAML_SETTING = re.compile(
    rf"""\s*(?:-\s+)?["']?{MODEL_KEY}["']?\s*:\s*(["']?)([\w.-]+)\1(?:\s+#.*)?\s*""",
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
                paragraph
                and indent < margins[-1]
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
                if paragraph and (
                    not item[2] or item[1] not in ("-", "+", "*", "1.", "1)")
                ):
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
                info = match[2].split(maxsplit=1)
                language = info[0].lower() if info else ""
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


def markdown_blocks(text):
    for _, language, _, body in markdown_fences(text):
        yield "." + language if language else "", body


def code_blocks(suffix, text):
    """Keep original source text for the document dependency check."""
    for _, code in source_blocks(suffix, text):
        yield code


def source_blocks(suffix, text):
    if suffix in (".md", ".mdx"):
        yield from markdown_blocks(text)
    elif suffix == ".ipynb":
        for cell in json.loads(text)["cells"]:
            source = "".join(cell["source"]).replace("\r\n", "\n")
            if cell["cell_type"] == "code":
                yield ".py", source
            elif cell["cell_type"] == "markdown":
                yield from markdown_blocks(source)
    else:
        yield suffix, text


def model_key(value):
    return isinstance(value, str) and re.fullmatch(MODEL_KEY, value, re.I)


def is_model_id(value):
    return isinstance(value, str) and re.fullmatch(r"[\w.-]+", value)


def assignments(node):
    if isinstance(node, ast.Assign):
        for target in node.targets:
            yield target, node.value
    elif isinstance(node, ast.AnnAssign):
        # A single quoted setting in a YAML or JS fence can parse as an annotation.
        yield node.target, node.value or node.annotation


def lookup_default(call):
    if len(call.args) == 2:
        return call.args[1]
    return next((kw.value for kw in call.keywords if kw.arg == "default"), None)


def python_defaults(node):
    """Yield expressions in model settings, request arguments and CLI options."""
    for target, value in assignments(node):
        if isinstance(target, ast.Name) and model_key(target.id):
            yield value
        elif isinstance(target, ast.Attribute) and model_key(target.attr):
            yield value
        elif isinstance(target, ast.Subscript) and model_key(
            getattr(target.slice, "value", None)
        ):
            yield value
    if isinstance(node, ast.keyword) and model_key(node.arg):
        yield node.value
    elif isinstance(node, ast.Dict):
        for key, value in zip(node.keys, node.values, strict=True):
            if isinstance(key, ast.Constant) and model_key(key.value):
                yield value
    elif isinstance(node, ast.arguments):
        positional = node.posonlyargs + node.args
        for arg, value in zip(
            reversed(positional), reversed(node.defaults), strict=False
        ):
            if model_key(arg.arg):
                yield value
        for arg, value in zip(node.kwonlyargs, node.kw_defaults, strict=True):
            if model_key(arg.arg):
                yield value
    elif isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
        lookup = node.values[0]
        if isinstance(lookup, ast.Call) and isinstance(lookup.func, ast.Attribute):
            if lookup.func.attr in ("get", "getenv") and lookup.args:
                if model_key(getattr(lookup.args[0], "value", None)):
                    yield node.values[-1]
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        options = {kw.arg: kw.value for kw in node.keywords}
        if node.func.attr in ("getenv", "get"):
            key = node.args[0] if node.args else options.get("key")
            if isinstance(key, ast.Constant) and model_key(key.value):
                yield lookup_default(node)
        elif node.func.attr == "add_argument":
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    if model_key(arg.value.lstrip("-").replace("-", "_")):
                        yield options.get("default")


def python_references(tree):
    """Resolve single-assignment module string constants within one code block."""
    writes = Counter(
        node.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)
    )
    writes.update(node.arg for node in ast.walk(tree) if isinstance(node, ast.arg))
    constants = {
        target.id: value
        for statement in tree.body
        for target, value in assignments(statement)
        if isinstance(target, ast.Name) and writes[target.id] == 1
    }
    # Visit each expression once, even with repeated defaults or cyclic aliases.
    pending = [value for node in ast.walk(tree) for value in python_defaults(node)]
    seen = set()
    while pending:
        value = pending.pop()
        if value in seen:
            continue
        seen.add(value)
        if isinstance(value, ast.Name):
            pending.append(constants.get(value.id))
        elif isinstance(value, ast.BoolOp) and isinstance(value.op, ast.Or):
            pending.append(value.values[-1])
        elif isinstance(value, ast.IfExp):
            pending.extend((value.body, value.orelse))
        elif isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute):
            if value.func.attr in ("get", "getenv"):
                pending.append(lookup_default(value))
            elif value.func.attr == "strip" and not (value.args or value.keywords):
                pending.append(value.func.value)
        elif isinstance(value, ast.Constant) and is_model_id(value.value):
            yield value.value

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            parts = []
            base = node.func
            while isinstance(base, ast.Attribute):
                parts.append(base.attr)
                base = base.value
            if isinstance(base, ast.Name):
                call = ".".join([base.id, *reversed(parts)]) + "("
                yield from sdk_paths(call)
        elif (
            node not in seen
            and isinstance(node, ast.Constant)
            and isinstance(node.value, str)
        ):
            if not re.search(r"\s", node.value) and (
                match := REST_PATH.match(node.value)
            ):
                yield match[1]


def sdk_paths(code):
    for resource in SDK_CALL.findall(code.replace(".fineTuning.", ".fine_tuning.")):
        yield "/v1/" + resource.replace(".", "/")


def config_references(suffix, text):
    if suffix in (".yml", ".yaml"):
        # Only inspect single-line scalar settings. Ignore indented block text.
        block_indent = None
        for line in text.splitlines():
            indent = len(line) - len(line.lstrip())
            if block_indent is not None:
                if not line.strip() or indent > block_indent:
                    continue
                block_indent = None
            if re.search(r":\s*[|>][-+0-9]*\s*(?:#.*)?$", line):
                block_indent = indent
            elif match := YAML_SETTING.fullmatch(line):
                yield match[2]
        return

    # JSON and TOML strings can contain entire source snippets. Read only actual keys.
    pending = [json.loads(text) if suffix == ".json" else tomllib.loads(text)]
    while pending:
        value = pending.pop()
        if isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, dict):
            for key, item in value.items():
                if model_key(key) and is_model_id(item):
                    yield item
                elif isinstance(item, (list, dict)):
                    pending.append(item)


def js_token(match):
    # Retain quoted property names, IDs and URLs. Mask prose and comments.
    token = match[0]
    body = token[1:-1]
    if token.startswith("/") or re.search(r"\s", body):
        return " "
    if is_model_id(body) or REST_PATH.match(body):
        return token
    return " "


def references(suffix, text):
    if suffix == ENV_EXAMPLE:
        for line in text.splitlines():
            if match := ENV_SETTING.fullmatch(line):
                yield match[2] or match[3]
        return
    if suffix in (".yml", ".yaml", ".toml", ".json"):
        yield from config_references(suffix, text)
        return
    for language, code in source_blocks(suffix, text):
        if language in JAVASCRIPT or language in (".javascript", ".typescript"):
            code = JS_TOKEN.sub(js_token, code)
        else:
            try:
                tree = ast.parse(code)
            except (SyntaxError, ValueError, RecursionError):
                # Non-Python fences, partial snippets and notebook magics.
                pass
            else:
                yield from python_references(tree)
                continue
        code = re.sub(r"(?m)^[ \t]*(?:#|//).*", "", code)
        yield from REST_PATH.findall(MODEL_PATH.sub(" ", code))
        yield from sdk_paths(code)
        matches = {
            m.span(1): m[1]
            for pattern in (MODEL, ENV_FALLBACK, JS_FALLBACK)
            for m in pattern.finditer(code)
        }
        yield from matches.values()


def counts(suffix, text, shutdowns, today):
    return Counter(
        model
        for model in map(str.lower, references(suffix, text))
        if model in shutdowns and shutdowns[model] <= today
    )


def git(*args, stderr=None):
    return subprocess.check_output(["git", *args], stderr=stderr).decode(
        "utf-8", errors="surrogateescape"
    )


def file_type(path):
    if path.suffix.lower() == ".json" and not CONFIG_JSON.search(path.stem):
        return None
    return ENV_EXAMPLE if path.name == ENV_EXAMPLE else path.suffix.lower()


def tracked(rev):
    names = git("ls-tree", "-rz", "--name-only", rev, "--", "examples", "articles")
    return {name for name in names.split("\0") if file_type(Path(name)) in EXTENSIONS}


def scan(changed, today, all_upcoming=False):
    dates = json.loads(DATES.read_text(encoding="utf-8"))
    dates.update(API_SHUTDOWNS)
    shutdowns = {model: date.fromisoformat(day) for model, day in dates.items()}
    warning_end = today + timedelta(days=WARNING_DAYS)
    cutoff = date.max if all_upcoming else warning_end
    files = tracked("HEAD")
    if changed:
        # GitHub checks out a PR merge commit. Its first parent is the target.
        previous = tracked("HEAD^1")
        files &= set(
            git("diff", "--no-renames", "--name-only", "-z", "HEAD^1", "HEAD").split(
                "\0"
            )
        )
    total = 0
    for name in sorted(files):
        path = Path(name)
        if path.is_symlink():
            continue
        suffix = file_type(path)
        found = counts(
            suffix,
            path.read_text(encoding="utf-8", errors="replace"),
            shutdowns,
            cutoff,
        )
        if changed and found and name in previous:
            found -= counts(suffix, git("show", f"HEAD^1:{name}"), shutdowns, cutoff)
        for model, count in sorted(found.items()):
            if shutdowns[model] > today:
                kind = "API" if model in API_SHUTDOWNS else "Model"
                message = (
                    f"{kind} {model} shuts down on {shutdowns[model]} UTC. "
                    f"Check {json.dumps(name)} ({count})."
                )
                if shutdowns[model] > warning_end:
                    print("Upcoming: " + message)
                elif os.environ.get("GITHUB_ACTIONS") == "true":
                    # JSON quoting escapes line breaks. Protect literal percent escapes too.
                    print("::warning::" + message.replace("%", "%25"))
                else:
                    print("Warning: " + message)
                continue
            print(
                f"File {json.dumps(name)} references {model} ({count}), shutdown {shutdowns[model]}"
            )
            total += count
    return total


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--changed", action="store_true", help="Fail on increased counts vs HEAD^1"
    )
    parser.add_argument(
        "--all-upcoming", action="store_true", help="Also list later shutdowns"
    )
    args = parser.parse_args()
    total = scan(args.changed, datetime.now(timezone.utc).date(), args.all_upcoming)
    label = "additional" if args.changed else "total"
    print(f"Found {total} {label} retired model or API references.")
    raise SystemExit(1 if args.changed and total else 0)
