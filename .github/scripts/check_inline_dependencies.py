"""Audit PEP 723 dependencies in committed Python examples on Python 3.14.

Install the pinned uv and packaging versions from dependency-review.yml.
Run this file from the repository root for a full audit of HEAD. In PRs,
--changed checks new advisories against the merge commit's first parent.
The weekly --report warns on the first match without publishing details.
Both full scans continue past individual failures and exit 2 if incomplete.
Run without flags locally to see the affected dependencies and advisory IDs.
This checks a fresh resolution, not installed packages or script lockfiles.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from functools import cache
from pathlib import Path

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name

LOCAL_CHECK = (
    "Run python -I .github/scripts/check_inline_dependencies.py locally for details."
)


class AuditError(ValueError):
    """A diagnostic that can be printed without quoting script or tool output."""


def executable(name):
    path = shutil.which(name)
    if not path or not os.path.isabs(path):
        raise AuditError(f"install {name} on an absolute PATH")
    return path


def requirements(content):
    """Accept a single inline block with index requirements for the CI target."""
    if b"# /// script" not in content:
        return ()
    lines = content.decode("utf-8-sig").replace("\r\n", "\n").split("\n")
    starts = [i for i, line in enumerate(lines) if line.rstrip() == "# /// script"]
    if not starts:
        return ()
    if len(starts) != 1 or lines.count("# ///") != 1:
        raise AuditError("expected one complete metadata block")
    end = lines.index("# ///", starts[0] + 1)
    block = lines[starts[0] + 1 : end]
    if not all(line == "#" or line.startswith("# ") for line in block):
        raise AuditError("invalid metadata comment")
    metadata = tomllib.loads("\n".join(line[2:] for line in block))
    if set(metadata) - {"dependencies", "requires-python"}:
        raise AuditError("custom script settings require manual review")
    python = metadata.get("requires-python", "")
    if not isinstance(python, str) or "3.14" not in SpecifierSet(python):
        raise AuditError("script does not support the audit target")
    dependencies = metadata.get("dependencies", [])
    if not isinstance(dependencies, list) or not all(
        isinstance(d, str) for d in dependencies
    ):
        raise AuditError("expected a list of requirements")
    parsed = []
    for item in dependencies:
        requirement = Requirement(item)
        if requirement.url or requirement.marker:
            raise AuditError("direct references and markers require manual review")
        parsed.append(str(requirement))
    return tuple(sorted(parsed))


@cache
def audit(dependencies):
    """Resolve metadata only. Never run a contributed script or build a package."""
    if not dependencies:
        return set()
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "metadata.py").write_text(
            '# /// script\n# requires-python = ">=3.14,<3.15"\n'
            f"# dependencies = {json.dumps(dependencies)}\n# ///\n",
            encoding="utf-8",
        )
        # Keep the runner's network settings without passing application credentials.
        env = {
            key: value
            for key, value in os.environ.items()
            if key
            in {
                "PATH",
                "HTTPS_PROXY",
                "HTTP_PROXY",
                "ALL_PROXY",
                "NO_PROXY",
                "SSL_CERT_FILE",
                "UV_CACHE_DIR",
            }
            or key.startswith(("UV_DEFAULT_INDEX", "UV_PROXY_INDEX"))
        }
        result = subprocess.run(  # noqa: S603 - fixed arguments, no script-provided flags
            [
                executable("uv"),
                "audit",
                "--no-build",
                "--no-config",
                "--no-sources",
                "--no-python-downloads",
                "--python-version",
                "3.14",
                "--script",
                "metadata.py",
                "--output-format",
                "json",
            ],
            cwd=tmp,
            env=env,
            capture_output=True,
            timeout=90,
        )
    if result.returncode not in (0, 1):
        raise AuditError(
            "uv could not resolve or audit the requirements without builds"
        )
    report = json.loads(result.stdout)
    summary = report["summary"]
    findings = report["vulnerabilities"]
    if summary["adverse_statuses"] or report["adverse_statuses"]:
        raise AuditError("package status needs review")
    if (
        summary["audited_packages"]
        < len({canonicalize_name(Requirement(d).name) for d in dependencies})
        or summary["vulnerabilities"] != len(findings)
        or bool(result.returncode) != bool(findings)
    ):
        raise AuditError("incomplete uv audit report")
    return {
        (canonicalize_name(row["dependency"]["name"]), row["id"]) for row in findings
    }


def git(*args):
    # Only fixed Git subcommands. Script paths appear inside HEAD:<path> blob IDs.
    return subprocess.check_output(  # noqa: S603
        [executable("git"), *args], stderr=subprocess.PIPE
    )


def tracked(rev):
    paths = git("ls-tree", "-rz", "--name-only", rev, "--", "examples")
    return {os.fsdecode(path) for path in paths.split(b"\0") if path.endswith(b".py")}


def scan(changed, *, report=False):
    try:
        files = tracked("HEAD")
        if changed:
            previous = tracked("HEAD^1")
            diff = git("diff", "--name-only", "--no-renames", "-z", "HEAD^1", "HEAD")
            files &= {os.fsdecode(p) for p in diff.split(b"\0")}
    except (OSError, subprocess.SubprocessError, AuditError):
        print(
            "Could not list scripts. Check the Git checkout and history.",
            file=sys.stderr,
        )
        return 2

    checked = total = failed = 0
    for path in sorted(files):
        # The Actions runner recognizes legacy workflow commands anywhere on a line.
        label = json.dumps(path).replace("#", r"\u0023")
        try:
            current = requirements(git("cat-file", "blob", f"HEAD:{path}"))
            if not current:
                continue
            before = ()
            if changed and path in previous:
                before = requirements(git("cat-file", "blob", f"HEAD^1:{path}"))
            if current == before:
                continue
            alerts = audit(current)
            if alerts and before:
                alerts = alerts - audit(before)
            checked += 1
        except (
            OSError,
            subprocess.SubprocessError,
            KeyError,
            RecursionError,
            TypeError,
            ValueError,
        ) as error:
            if not report:
                reason = (
                    str(error)
                    if isinstance(error, AuditError)
                    else "check metadata and uv availability"
                )
                print(f"Could not audit {label} ({reason}).", file=sys.stderr)
            if changed:
                return 2
            failed += 1
            continue
        if not alerts:
            continue
        if report:
            if total == 0:
                # A later resolution can outlast the job. Publish the first count now.
                noun = "match" if len(alerts) == 1 else "matches"
                print(
                    f"::warning::Found {len(alerts)} advisory {noun} so far. {LOCAL_CHECK}",
                    flush=True,
                )
        else:
            print(f"Review dependencies in {label}")
            if changed:
                print("Run the full check locally for package and advisory IDs.")
            else:
                for package, advisory in sorted(alerts):
                    print(f"  {package} {advisory}")
                sys.stdout.flush()
        total += len(alerts)
    if failed:
        noun = "match" if total == 1 else "matches"
        print(
            f"Incomplete audit. {checked} checked, {failed} failed. "
            f"{total} confirmed advisory {noun}.",
            file=sys.stderr,
        )
        if report and not total:
            print(LOCAL_CHECK, file=sys.stderr)
        return 2
    print(
        f"Audited {checked} scripts. Found {total} {'new' if changed else 'total'} advisory matches."
    )
    return int(total > 0 and not report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--changed", action="store_true", help="Compare HEAD with HEAD^1")
    mode.add_argument(
        "--report", action="store_true", help="Warn on matches and omit finding details"
    )
    args = parser.parse_args()
    raise SystemExit(scan(args.changed, report=args.report))
