"""Prepare the local Vite UI for a Python example before starting its server."""

import hashlib
import os
import shutil
import subprocess
from pathlib import Path


def ensure_frontend(project: Path, source: Path) -> None:
    """Reinstall only on lock changes and rebuild only on frontend changes."""
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit("Install Node.js 24 with npm to run the browser UI.")

    def run(*args: str) -> None:
        # The build doesn't need the server's data or API credentials.
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in {"OPENAI_API_KEY", "WAREHOUSE_URL"}
        }
        subprocess.run([npm, *args], cwd=project, env=env, check=True)  # noqa: S603

    modules = project / "node_modules"
    lock_stamp = modules / ".cookbook-lock"
    digest = hashlib.sha256((project / "package-lock.json").read_bytes())
    digest.update((project / "package.json").read_bytes())
    if (
        not (modules / "vite/package.json").is_file()
        or not lock_stamp.is_file()
        or lock_stamp.read_text() != digest.hexdigest()
    ):
        run("ci", "--include=dev", "--ignore-scripts", "--no-audit", "--no-fund")
        lock_stamp.write_text(digest.hexdigest())

    files = [project / "tsconfig.json", project / "vite.config.ts"]
    for folder, dirs, names in source.walk():
        dirs[:] = [
            d
            for d in dirs
            if d not in {"node_modules", "dist"} and not d.startswith(".")
        ]
        files.extend(folder / name for name in names if not name.startswith("."))
    for path in sorted(files):
        digest.update(path.relative_to(project).as_posix().encode())
        digest.update(path.read_bytes())

    dist = project / "dist"
    build_stamp = modules / ".cookbook-build"
    if (
        not (dist / "index.html").is_file()
        or not (dist / "assets").is_dir()
        or not build_stamp.is_file()
        or build_stamp.read_text() != digest.hexdigest()
    ):
        run("run", "build")
        build_stamp.write_text(digest.hexdigest())
