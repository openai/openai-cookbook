"""Check exact PyPI pins in example and article code blocks without running them.

From the repository root, run
uv run --project .github --locked python -I .github/scripts/check_doc_pins.py.
Inspect standalone pip install commands, uv run with one requirement per
--with, and lines with just one quoted requirement in closed Markdown
fences and notebook cells. Skip shell logic and dynamic values. Only public
PyPI releases are supported. Ranges and transitive dependencies are outside
this check. No shell, installer or notebook kernel runs. The PR check
compares occurrence counts per document against the merge's first parent.
"""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime
from http.client import HTTPException
from pathlib import Path
from urllib.request import HTTPRedirectHandler, build_opener

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_inline_dependencies import git
from check_models import code_blocks

DATA_ERRORS = (OSError, KeyError, TypeError, ValueError, RecursionError)
LOCAL = "For details, run `uv run --project .github --locked python -I .github/scripts/check_doc_pins.py` locally."
PIP = re.compile(
    r"^(?:uv\s+|(?:\S+[/\\])?py(?:thon[\d.]*)?(?:\.exe)?\s+"
    r"(?:-[\d.]+\s+)?(?:-I\s+)?-m\s+)?"
    r"(?:\S+[/\\])?pip[\d.]*(?:\.exe)?\s+"
)
# Match complete quoted arguments and escapes before considering a comment.
SHELL_TEXT = re.compile(r"""'[^'\n]*'|"(?:[^"\\\n]|\\.)*"|\\.|(?<!\S)#.*""")
PIP_VALUES = frozenset(
    """
    --python --log --keyring-provider --proxy --retries --timeout --exists-action
    --trusted-host --cert --client-cert --cache-dir --use-feature --use-deprecated
    --resume-retries -r --requirement -c --constraint --build-constraint
    --requirements-from-script -e --editable -t --target --platform --python-version
    --implementation --abi --root --prefix --src --upgrade-strategy -C
    --config-settings --progress-bar --root-user-action --report --group
    --all-releases --only-final --no-binary --only-binary -i --index-url
    --extra-index-url -f --find-links --uploaded-prior-to
""".split()
)
UV_RUN = re.compile(r"^uv\s+run\s+")
# Value-taking flags in the CI version of uv run. A separate option value
# is not the program name. Other flags can use --option=value.
UV_VALUES = frozenset(
    """
    --extra --no-extra --group --no-group --only-group --no-editable-package
    --env-file --with-editable --with-requirements --package --python-platform
    --index --default-index -i --index-url --extra-index-url -f --find-links
    --index-strategy --keyring-provider -P --upgrade-package --upgrade-group
    --resolution --prerelease --prerelease-package --fork-strategy --exclude-newer
    --exclude-newer-package --no-sources-package --reinstall-package --link-mode
    -C --config-setting --config-settings-package --no-build-isolation-package
    --no-build-package --no-binary-package --cache-dir --refresh-package
    -p --python --color --tls-ca-store --allow-insecure-host --directory
    --project --config-file
""".split()
)


def arguments(command):
    # Only inspect the leading command.
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|")
    lexer.whitespace_split = True
    lexer.commenters = ""
    for word in lexer:
        if word.startswith((";", "&", "|")):
            break
        yield word


def pip_requirements(command):
    words = arguments(command)
    installing = False
    for word in words:
        if word in PIP_VALUES:
            next(words, None)
        elif word.startswith("-"):
            continue
        elif installing:
            yield word
        elif word == "install":
            installing = True
        else:
            break


def uv_requirements(command):
    words = arguments(command)
    for word in words:
        # Arguments after the command belong to the program, even without --.
        if word in {"-", "--"} or not word.startswith("-"):
            break
        if word in {"--with", "-w"}:
            yield next(words, "")
        elif word.startswith("--with="):
            yield word.removeprefix("--with=")
        elif word.startswith("-w"):
            yield word[2:].removeprefix("=")
        elif word in UV_VALUES:
            next(words, None)


def candidates(line):
    line = line.strip().lstrip("$%!").lstrip()
    if match := PIP.match(line):
        return pip_requirements(line[match.end() :])
    if match := UV_RUN.match(line):
        return uv_requirements(line[match.end() :])
    # A Python list may be unpacked into a pip call in a later cell.
    if match := re.fullmatch(r"""(?:"([^"]+)"|'([^']+)'),?""", line):
        return [match[1] or match[2]]
    return []


def pins(suffix, text):
    found = Counter()
    for block in code_blocks(suffix, text.replace("\r\n", "\n")):
        # A comment cannot continue the next line. Keep URL fragments intact.
        block = SHELL_TEXT.sub(lambda m: "" if m[0].startswith("#") else m[0], block)
        for line in block.replace("\\\n", "").splitlines():
            if "==" not in line:
                continue
            for token in candidates(line):
                if "==" not in token:
                    continue
                try:
                    req = Requirement(token)
                except InvalidRequirement:
                    continue
                if req.url or len(req.specifier) != 1:
                    continue
                spec = next(iter(req.specifier))
                if spec.operator == "==" and "*" not in spec.version:
                    found[canonicalize_name(req.name), str(Version(spec.version))] += 1
    return found


class NoRedirect(HTTPRedirectHandler):
    """Keep requests on PyPI, including when using the system HTTPS proxy."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def release_advisories(name, version):
    """Query one public release. Never follow redirects or download a distribution."""
    url = f"https://pypi.org/pypi/{name}/{version}/json"
    with build_opener(NoRedirect).open(url, timeout=10) as response:
        if response.status != 200:
            raise ValueError("release unavailable")
        raw = response.read(4_000_001)
        if len(raw) > 4_000_000:
            raise ValueError("oversized response")
        data = json.loads(raw)
    info = data["info"]
    if (
        not isinstance(info["name"], str)
        or not isinstance(info["version"], str)
        or canonicalize_name(info["name"]) != name
        or Version(info["version"]) != Version(version)
        or not isinstance(data["vulnerabilities"], list)
    ):
        raise ValueError("unexpected release metadata")
    return data["vulnerabilities"]


def advisory_status(entries):
    """Preserve a match even if a different record has a malformed withdrawal."""
    hit = incomplete = False
    for entry in entries:
        try:
            withdrawn = entry["withdrawn"]
            if withdrawn is None:
                hit = True
            elif datetime.fromisoformat(withdrawn).tzinfo is None:
                incomplete = True
        except (KeyError, TypeError, ValueError):
            incomplete = True
    return hit, incomplete


def documents(rev):
    paths = git("ls-tree", "-rz", "--name-only", rev, "--", "articles", "examples")
    return {
        os.fsdecode(p)
        for p in paths.split(b"\0")
        if p.lower().endswith((b".md", b".mdx", b".ipynb"))
    }


def read(rev, path):
    src = git("cat-file", "blob", f"{rev}:{path}").decode("utf-8-sig")
    return pins(Path(path).suffix.lower(), src)


def scan(changed, report):
    # Group before querying so each release needs at most one request.
    sources = defaultdict(list)
    failed = matches = 0
    ci = changed or report
    try:
        files = documents("HEAD")
        if changed:
            previous = documents("HEAD^1")
            diff = git("diff", "--no-renames", "--name-only", "-z", "HEAD^1", "HEAD")
            files &= {os.fsdecode(p) for p in diff.split(b"\0")}
    except (OSError, ValueError, subprocess.SubprocessError):
        print(
            "Could not list documents. Check the Git checkout and history.",
            file=sys.stderr,
        )
        return 2

    for path in sorted(files):
        try:
            current = read("HEAD", path)
            if current and changed and path in previous:
                current -= read("HEAD^1", path)
            for pin in current:
                sources[pin].append(path)
        except (*DATA_ERRORS, subprocess.SubprocessError):
            failed += 1
            if not ci:
                print("Could not inspect", json.dumps(path), file=sys.stderr)

    # Bound registry traffic even if a proposed document contains a long package list.
    if changed and len(sources) > 50:
        print("Check at most 50 new Python releases per pull request.", file=sys.stderr)
        return 2
    for (name, version), paths in sorted(sources.items()):
        try:
            hit, incomplete = advisory_status(release_advisories(name, version))
        except (*DATA_ERRORS, HTTPException):
            hit, incomplete = False, True
        if incomplete:
            failed += 1
            if not ci:
                print(f"Could not verify {name}=={version}.", file=sys.stderr)
        if not hit:
            continue
        matches += 1
        if not ci:
            print(f"Review {name}=={version} in {json.dumps(paths)}", flush=True)
        elif matches == 1:
            level = "warning" if report else "error"
            print(
                f"::{level}::Found a pinned release with a published advisory. {LOCAL}",
                flush=True,
            )

    if failed:
        print(f"Incomplete document check. {LOCAL}", file=sys.stderr)
        return 2
    print(f"Checked {len(sources)} distinct releases in documentation.")
    return int(matches > 0 and not report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--changed", action="store_true", help="Check increased pin counts since HEAD^1"
    )
    mode.add_argument(
        "--report", action="store_true", help="Warn without listing affected pins"
    )
    args = parser.parse_args()
    raise SystemExit(scan(args.changed, args.report))
