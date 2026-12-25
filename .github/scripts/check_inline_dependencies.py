"""Audit PEP 723 dependencies on Python 3.14 or check tracked uv projects.

Use uv run --project .github --locked python -I to load the audit dependencies.
Run this file from the repository root for a full audit of HEAD. In PRs,
--changed checks new advisories against the merge commit's first parent.
The weekly --report warns on the first match without publishing details.
Both full scans continue past individual failures and exit 2 if incomplete.
Run without flags locally to see the affected dependencies and advisory IDs.
The default checks a fresh resolution, not installed packages or script lockfiles.
Use --locks instead to audit project locks, including extras and dev groups,
in a clean checkout. Combine it with --report for summary-only weekly CI.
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

LOCAL_CHECK = "For details, run `uv run --project .github --locked python -I .github/scripts/check_inline_dependencies.py` locally."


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
        minimum = len({canonicalize_name(Requirement(d).name) for d in dependencies})
        return run_audit(
            tmp, ["--python-version", "3.14", "--script", "metadata.py"], minimum
        )


def run_audit(cwd, args, minimum):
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
            *args,
            "--output-format",
            "json",
        ],
        cwd=cwd,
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
    if summary["adverse_statuses"] != 0 or report["adverse_statuses"] != []:
        raise AuditError("package status needs review")
    if (
        not isinstance(findings, list)
        or type(summary["audited_packages"]) is not int
        or summary["audited_packages"] < minimum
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


def scan_locks(*, report=False):
    """Audit every tracked project, without printing findings in CI."""
    try:
        paths = git(
            "ls-files", "-z", "--", ".github/uv.lock", ":(glob)examples/**/uv.lock"
        ).split(b"\0")
    except (OSError, subprocess.SubprocessError, AuditError):
        print("Could not list project locks.", file=sys.stderr)
        return 2

    checked = failed = matches = 0
    for name in filter(None, paths):
        lock = Path(os.fsdecode(name))
        try:
            for path in (lock, lock.with_name("pyproject.toml")):
                if not path.is_file() or path.resolve() != path.absolute():
                    raise AuditError("expected regular project files")
            packages = tomllib.loads(lock.read_text(encoding="utf-8"))["package"]
            releases = {
                (pkg["name"], pkg["version"])
                for pkg in packages
                if "registry" in pkg["source"]
            }
            alerts = run_audit(lock.parent, ["--locked"], max(1, len(releases)))
        except (
            OSError,
            subprocess.SubprocessError,
            KeyError,
            RecursionError,
            TypeError,
            ValueError,
        ):
            failed += 1
            if not report:
                print("Could not audit", json.dumps(str(lock)), file=sys.stderr)
            continue
        checked += 1
        matches += len(alerts)
        if alerts and not report:
            print(json.dumps(str(lock)))
            for package, advisory in sorted(alerts):
                print(f"  {package} {advisory}")

    print(
        f"Audited {checked} locks. {failed} failed. Found {matches} advisory matches."
    )
    if report and (matches or failed or not checked):
        level = "error" if failed or not checked else "warning"
        print(
            f"::{level}::For details, run `uv run --project .github --locked python -I .github/scripts/check_inline_dependencies.py --locks` locally."
        )
    if failed or not checked:
        return 2
    return int(matches > 0 and not report)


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
    parser.add_argument(
        "--locks", action="store_true", help="Audit all tracked uv projects"
    )
    args = parser.parse_args()
    if args.locks:
        if args.changed:
            parser.error("--locks requires a full scan")
        raise SystemExit(scan_locks(report=args.report))
    raise SystemExit(scan(args.changed, report=args.report))
