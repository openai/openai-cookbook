"""Scan pinned training data as bytes. Never import or execute a target."""

import ast
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import PurePosixPath

REPOSITORY = "https://github.com/OWASP/crAPI"
REVISION = "700f03d12a392d9e408260b4beae72ed02a4a1a4"
# Each expected alert is (rule number without the B/S prefix, source line).
TARGETS = {
    "services/workshop/crapi/merchant/views.py": (
        "118fbc0232b24093ece778ab173948026242fb67ee12199ef788ff2162627981",
        [(113, 87), (501, 91)],
    ),
    "services/workshop/crapi/shop/views.py": (
        "2a7002e0d47f6bf958742a45bfd098f37b7a563c9e90242dfa213f6972550f49",
        [(501, 148), (608, 389)],
    ),
    "services/workshop/utils/jwt.py": (
        "3fb53749f509c4e0f021ff023469c4a92ba9486727f6a8aef9c6f0803e6dd8b6",
        [(113, 53), (501, 54)],
    ),
}

# Text input for two scanners. Even the offline example never executes this code.
DEMO = (
    b"import requests\n\ndef fetch(url):\n    return requests.get(url, verify=False)\n"
)
TAGS = {113: "missing_timeout", 501: "disabled_verification", 608: "assembled_sql"}


@dataclass(frozen=True)
class Site:
    path: str
    line: int
    call: str
    alerts: tuple[tuple[int, int], ...]

    @property
    def identifier(self):
        return f"{self.path}#L{self.line}"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Do not follow redirects for pinned source.")


def download(path: str) -> bytes:
    digest, _ = TARGETS[path]
    url = f"https://raw.githubusercontent.com/OWASP/crAPI/{REVISION}/{path}"
    opener = urllib.request.build_opener(NoRedirect())
    with opener.open(url, timeout=20) as response:
        data = response.read(1_000_000)
        if response.geturl() != url or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Training source changed.")
    return data


def scanner(tool: str, source: bytes) -> list[tuple[int, int]]:
    """Only known inputs reach these commands. Each runs without project config."""
    args = {
        "bandit": ["bandit", "--ignore-nosec", "-f", "json", "-"],
        "ruff": [
            "ruff",
            "check",
            "--isolated",
            "--no-cache",
            "--ignore-noqa",
            "--select",
            "S",
            "--output-format",
            "json",
            "-",
        ],
    }
    with tempfile.TemporaryDirectory() as tmp:
        result = subprocess.run(
            [sys.executable, "-I", "-m", *args[tool]],
            cwd=tmp,
            env={
                "HOME": tmp,
                "PATH": os.defpath,
                "XDG_CACHE_HOME": tmp,
                "XDG_CONFIG_HOME": tmp,
            },
            input=source,
            capture_output=True,
            timeout=30,
        )
    # Both tools return 1 for findings. A tool error or empty result cannot pass.
    if result.returncode != 1:
        raise ValueError(f"{tool} did not report the expected findings.")
    payload = json.loads(result.stdout)
    if tool == "bandit":
        if payload["errors"] or "<stdin>" not in payload["metrics"]:
            raise ValueError("Bandit coverage incomplete.")
        rows = payload["results"]
        prefix, filename, field = "B", "<stdin>", "test_id"
    else:
        rows = payload
        prefix, filename, field = "S", "-", "code"
    found = []
    for row in rows:
        rule = row[field]
        line = row["line_number"] if tool == "bandit" else row["location"]["row"]
        if (
            row["filename"] != filename
            or rule not in {f"{prefix}{n}" for n in TAGS}
            or type(line) is not int
        ):
            raise ValueError("Unexpected scanner evidence.")
        found.append((int(rule[1:]), line))
    return sorted(found)


def inspect_file(path: str, data: bytes, expected: list[tuple[int, int]]) -> list[Site]:
    observed = scanner("bandit", data)
    if observed != expected:
        raise ValueError("Recheck bandit findings against the pinned locations.")
    if scanner("ruff", data) != observed:
        raise ValueError("Recheck ruff findings against the pinned locations.")
    text = data.decode("utf-8")
    tree = ast.parse(text)
    grouped = {}
    for rule, line in observed:
        calls = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and node.lineno <= line <= node.end_lineno
        ]
        if len(calls) != 1:
            raise ValueError("Expected one unambiguous enclosing call.")
        grouped.setdefault(calls[0], []).append((rule, line))

    sites = []
    for node, alerts in grouped.items():
        call = ast.get_source_segment(text, node)
        if not call or len(call) > 1000:
            raise ValueError("Expected a short source expression.")
        sites.append(Site(path, node.lineno, call, tuple(alerts)))
    return sites


def collect(remote: bool) -> list[Site]:
    if not remote:
        return inspect_file("fixture.py", DEMO, [(113, 4), (501, 4)])
    sites = []
    for path, (_, expected) in TARGETS.items():
        sites.extend(inspect_file(path, download(path), expected))
    if len(sites) != 4 or len({s.identifier for s in sites}) != 4:
        raise ValueError("Recheck call sites before sending evidence.")
    return sites


def repository_label(repository: str | None) -> str:
    return PurePosixPath(repository).name if repository else "fixture"
