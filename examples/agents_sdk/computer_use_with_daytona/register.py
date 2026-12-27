"""Fill a synthetic conference form in a disposable Daytona desktop."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

from agents import (
    Agent,
    AsyncComputer,
    Button,
    ComputerTool,
    Environment,
    Runner,
    trace,
)
from daytona import AsyncDaytona
from daytona.v0 import CreateSandboxFromSnapshotParams

ROOT = Path(__file__).resolve().parent

logger = logging.getLogger("computer_use_with_daytona")

_DEFAULT_WIDTH, _DEFAULT_HEIGHT = 1024, 768

# CUA emits DOM KeyboardEvent.key-style names (for example "ArrowDown"); Daytona
# uses robotgo key names internally. Lowercase, then translate the few that
# differ. Keys not in the table pass through unchanged.
_CUA_KEY_TO_DAYTONA: dict[str, str] = {
    "arrowdown": "down",
    "arrowleft": "left",
    "arrowright": "right",
    "arrowup": "up",
    "option": "alt",
    "super": "cmd",
    "win": "cmd",
}


def _normalize_key(key: str) -> str:
    if len(key) > 1:
        key = _CUA_KEY_TO_DAYTONA.get(key.lower(), key.lower())
    return key


class DaytonaAsyncComputer(AsyncComputer):
    """AsyncComputer implementation backed by a Daytona sandbox desktop."""

    def __init__(
        self,
        sandbox: Any,
        *,
        width: int = _DEFAULT_WIDTH,
        height: int = _DEFAULT_HEIGHT,
    ) -> None:
        self._sandbox = sandbox
        self._width = width
        self._height = height

    async def __aenter__(self) -> DaytonaAsyncComputer:
        await self._sandbox.computer_use.start()
        # Give Xvfb, the window manager, and the VNC server a moment to come up.
        await asyncio.sleep(2)
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        try:
            await self._sandbox.computer_use.stop()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Failed to stop computer-use processes", exc_info=True)

    @property
    def environment(self) -> Environment:
        # CUA's Environment enum is {"windows", "mac", "ubuntu", "browser"} — there is
        # no generic "linux", so "ubuntu" is the right value for any Linux desktop
        # (the snapshot here is Debian) since it selects Linux-style UI conventions.
        return "ubuntu"

    @property
    def dimensions(self) -> tuple[int, int]:
        return (self._width, self._height)

    async def screenshot(self) -> str:
        response = await self._sandbox.computer_use.screenshot.take_full_screen()
        if not response.screenshot:
            raise RuntimeError("Daytona returned an empty screenshot")
        return response.screenshot

    async def click(self, x: int, y: int, button: Button) -> None:
        if button not in ("left", "right"):
            logger.warning("Daytona does not support %s clicks; ignoring.", button)
            return
        await self._sandbox.computer_use.mouse.click(x, y, button)

    async def double_click(self, x: int, y: int) -> None:
        await self._sandbox.computer_use.mouse.click(x, y, "left", True)

    async def scroll(self, x: int, y: int, scroll_x: int, scroll_y: int) -> None:
        if scroll_y != 0:
            direction = "down" if scroll_y > 0 else "up"
            amount = max(1, abs(scroll_y) // 100)
            await self._sandbox.computer_use.mouse.scroll(x, y, direction, amount)
        if scroll_x != 0:
            logger.warning(
                "Daytona does not support horizontal scrolling; ignoring scroll_x=%d.",
                scroll_x,
            )

    async def type(self, text: str) -> None:
        await self._sandbox.computer_use.keyboard.type(text)

    async def wait(self) -> None:
        await asyncio.sleep(1)

    async def move(self, x: int, y: int) -> None:
        await self._sandbox.computer_use.mouse.move(x, y)

    async def keypress(self, keys: list[str]) -> None:
        if not keys:
            return
        if len(keys) == 1:
            await self._sandbox.computer_use.keyboard.press(_normalize_key(keys[0]))
        else:
            # Multiple keys: treat the last as the primary key, the rest as modifiers.
            *modifiers, key = keys
            await self._sandbox.computer_use.keyboard.press(
                _normalize_key(key), [_normalize_key(m) for m in modifiers]
            )

    async def drag(self, path: list[tuple[int, int]]) -> None:
        if len(path) < 2:
            return
        # Daytona drag takes start -> end; chain segments for multi-point paths.
        for i in range(len(path) - 1):
            sx, sy = path[i]
            ex, ey = path[i + 1]
            await self._sandbox.computer_use.mouse.drag(sx, sy, ex, ey)


# Desktop snapshot that ships with a browser and a desktop environment.
_DESKTOP_SNAPSHOT = "daytonaio/sandbox:0.6.0"

# Where the form lives inside the sandbox, and the port we serve it on.
_FORM_DIR = "/home/daytona/form"
_SERVER_PORT = 8080

# The applicant facts the agent must enter.
APPLICANT_DATA = (ROOT / "fake_applicant_data.txt").read_text(encoding="utf-8")

INSTRUCTIONS = """\
You control a remote Linux desktop via mouse, keyboard, and screenshots.
A conference registration form is being served at http://localhost:8080.

When asked to fill the form:
1. Open a browser (look for one in the taskbar or application menu).
2. Navigate to http://localhost:8080.
3. Fill every field using the applicant data the user provides. The form
   spans multiple sections, so scroll down to see them all.
4. Click "Complete Registration".
5. When you see the "Registration Complete!" confirmation, take a screenshot
   and say DONE.
"""

TASK = f"Fill the conference registration form with this applicant data:\n\n{APPLICANT_DATA}"


async def fill_form(sandbox):
    form_html = (ROOT / "form.html").read_bytes()
    await sandbox.fs.create_folder(_FORM_DIR, "0755")
    await sandbox.fs.upload_file(form_html, f"{_FORM_DIR}/index.html")
    print(f"Form uploaded to {_FORM_DIR}/index.html")

    await sandbox.process.exec(
        f"sh -c 'cd {_FORM_DIR} && python3 -m http.server {_SERVER_PORT} --bind 127.0.0.1 "
        f"> /tmp/httpd.log 2>&1 &'"
    )

    # Poll until the server answers (or fail after a few seconds).
    for _ in range(10):
        check = await sandbox.process.exec(
            f"curl -sf -o /dev/null http://localhost:{_SERVER_PORT}/"
        )
        if check.exit_code == 0:
            break
        await asyncio.sleep(0.5)
    else:
        raise RuntimeError(f"HTTP server did not respond on port {_SERVER_PORT}")

    print(f"HTTP server started on port {_SERVER_PORT}")

    async with DaytonaAsyncComputer(sandbox) as computer:
        recording = await sandbox.computer_use.recording.start("form-fill")
        print(f"Recording started: {recording.id}")

        try:
            with trace("Daytona form-fill demo"):
                agent = Agent(
                    name="Form filler",
                    instructions=INSTRUCTIONS,
                    tools=[ComputerTool(computer=computer)],
                    model="gpt-5.4",
                )
                result = await Runner.run(agent, TASK, max_turns=50)
                print(f"\n--- Final output ---\n{result.final_output}")
        finally:
            stopped = await sandbox.computer_use.recording.stop(recording.id)
            print(f"\nRecording stopped: {stopped.file_name} ({stopped.status})")

            local_recording_path = str(
                Path(tempfile.mkdtemp(prefix="daytona-recording-", dir=Path.cwd()))
                / "form-fill.mp4"
            )
            await sandbox.computer_use.recording.download(
                recording.id, local_recording_path
            )
            print(f"Recording downloaded to: {local_recording_path}")


async def run_desktop():
    # The desktop snapshot and computer-use controls use Daytona's v0 API.
    async with AsyncDaytona() as client:
        daytona = client.v0
        sandbox = await daytona.create(
            CreateSandboxFromSnapshotParams(snapshot=_DESKTOP_SNAPSHOT)
        )
        try:
            await fill_form(sandbox)
        finally:
            await daytona.delete(sandbox)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help="Create a billed sandbox, call the model and save the recording.",
    )
    args = parser.parse_args()
    if not args.live:
        html = (ROOT / "form.html").read_text(encoding="utf-8")
        if "Complete Registration" not in html or not APPLICANT_DATA.strip():
            raise RuntimeError("Missing registration form or example applicant.")
        print(
            "Form and applicant loaded. Shortcut translation:",
            [_normalize_key(k) for k in ["Control", "ArrowDown"]],
        )
        return
    if not all(os.environ.get(k) for k in ("DAYTONA_API_KEY", "OPENAI_API_KEY")):
        parser.error("Set DAYTONA_API_KEY and OPENAI_API_KEY.")
    asyncio.run(run_desktop())


if __name__ == "__main__":
    main()
