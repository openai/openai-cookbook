# Computer Use Agents in Daytona Sandboxes

Plenty of useful work still lives behind browser UIs with no public API: third-party dashboards, admin panels, form-heavy workflows. The [Agents SDK](https://openai.github.io/openai-agents-python/)'s Computer Use tool lets an agent see and control a desktop. In this cookbook, we use a [Daytona](https://www.daytona.io/) sandbox as the source of that desktop.

The Computer Use tool needs just a handful of primitives to drive a desktop: screenshot, click, type, scroll, press keys. A Daytona sandbox wraps a Linux desktop (browser included) in a Python SDK that exposes exactly those primitives. A thin adapter implementing the Agents SDK's `AsyncComputer` interface plugs the sandbox into the tool.

The agent loop runs in this example while the sandbox does the actual clicking and typing. As a demo, in this cookbook we have an agent fill out a web form. The form itself is served inside the sandbox on `localhost:8080`, and the live run saves an `.mp4` on your machine.

The same pattern works for any task you'd describe as "open an app, navigate somewhere, interact with the screen": testing UI flows end-to-end, driving legacy desktop software, or any workflow that only exists as a human-facing interface.

Below you can watch an agent drive the sandbox to fill out a multi-section form.

[Watch the original form-filling recording](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/computer_use_with_daytona/registration.mp4).

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/computer_use_with_daytona/register.py).

```bash
cd examples/agents_sdk/computer_use_with_daytona
uv run --python 3.12 --locked register.py
```

The preview reads the bundled HTML and fictional applicant and prints the shortcut translation. It never creates a desktop.

```text
Form and applicant loaded. Shortcut translation: ['control', 'down']
```

## The computer-use adapter

The Agents SDK's [Computer Use tool](https://developers.openai.com/api/docs/guides/tools-computer-use) works against any object that implements the `AsyncComputer` interface: a screenshot method that returns a base64 PNG, plus `click`, `double_click`, `scroll`, `type`, `keypress`, `move`, `drag`, and `wait`. The harness drives this interface; the model never talks to Daytona directly.

Daytona's desktop sandbox exposes a matching API under `sandbox.computer_use.*`: `screenshot.take_full_screen()`, `mouse.click/move/scroll/drag`, `keyboard.type/press`, plus `start()` / `stop()` for the underlying Xvfb and VNC processes. The `DaytonaAsyncComputer` class in the script is the adapter between the two.

For shortcuts, `keypress` treats the last key as the primary key and passes the preceding keys as modifiers. Try this translation alongside `register.py` in the example environment.

```python
from register import _normalize_key

*modifiers, key = ["Control", "ArrowDown"]
print(_normalize_key(key), [_normalize_key(m) for m in modifiers])
```

```text
down ['control']
```

The adapter passes these arguments to `keyboard.press`. To see the result of an action, the SDK calls this method on `DaytonaAsyncComputer`. An empty image stops the run before the next model turn.

```python
async def screenshot(self) -> str:
    response = await self._sandbox.computer_use.screenshot.take_full_screen()
    if not response.screenshot:
        raise RuntimeError("Daytona returned an empty screenshot")
    return response.screenshot
```

## The form, the data, and the prompt

The form we'll fill lives in `form.html` in this folder. It is a single-page HTML registration form with five fieldsets: personal info, professional details, conference preferences, travel/accommodation, and additional info. The fields cover text inputs, emails, phone, dates, `<select>` dropdowns, radio groups, multi-select checkbox groups with a maximum limit, and a textarea. It also includes client-side validation and a confirmation view, so we can visually tell the run succeeded.

We tell the agent what to do in three parts:

- `APPLICANT_DATA`: the facts the agent must enter, loaded from `fake_applicant_data.txt` in this folder.
- `INSTRUCTIONS`: the system prompt, guidance on filling the form.
- `TASK`: the short user turn that kicks off the run.

The last two lines of `INSTRUCTIONS` specify how to verify the submission.

```text
4. Click "Complete Registration".
5. When you see the "Registration Complete!" confirmation, take a screenshot
   and say DONE.
```

We also pin the sandbox snapshot and the server port here. The snapshot `daytonaio/sandbox:0.6.0` is the Daytona-published image with a desktop environment and a browser preinstalled.

## Create a disposable desktop

Set `DAYTONA_API_KEY` and `OPENAI_API_KEY` in your environment. The live run creates a billed sandbox, sends screenshots to the model, records a trace and saves a video locally. Model calls also incur charges. Use only the supplied fictional data. Never put credentials or personal information into the form. Review the snapshot and network policy before running the example.

```bash
uv run --python 3.12 --locked register.py --live
```

## Serve the form inside the sandbox

We upload `form.html` into the sandbox and serve it with `python3 -m http.server` on port 8080. Two small details:

1. We use the byte-upload form of `sandbox.fs.upload_file`. We read `form.html` on the host and push the bytes to `/home/daytona/form/index.html`.
2. `sandbox.process.exec(...)` waits for the child's stdout/stderr pipes to close, so a naive `python3 -m http.server &` would hang even though the shell exits — the backgrounded server keeps those pipes open. Redirecting stdout/stderr to a log file closes the inherited pipes, so `exec` returns immediately and the server keeps running.

The server binds to `127.0.0.1` inside the sandbox. The script polls the server before starting the recording. Look for these lines in a live run.

```text
Form uploaded to /home/daytona/form/index.html
HTTP server started on port 8080
```

## Run the agent

This is the main event. We:

1. Enter the `DaytonaAsyncComputer` context manager, which starts the sandbox's computer-use processes (Xvfb, window manager, VNC).
2. Start a session recording. The `start` method on `sandbox.computer_use.recording` returns a handle we need later to stop and download.
3. Build the `Agent` with a single tool, `ComputerTool(computer=computer)`, and run it with `Runner.run(...)` inside a `trace(...)` block so the run shows up in the OpenAI [traces dashboard](https://platform.openai.com/traces).
4. In a `finally` block, stop the recording by ID and download it to `form-fill.mp4` in a new local directory.

Here’s the recording and agent loop from `fill_form`, shortened to show the 50-turn limit and the cleanup path. The full script downloads the video after stopping the recording.

```python
from agents import Agent, ComputerTool, Runner, trace

from register import INSTRUCTIONS, TASK, DaytonaAsyncComputer


async def record_run(sandbox):
    async with DaytonaAsyncComputer(sandbox) as computer:
        recording = await sandbox.computer_use.recording.start("form-fill")
        try:
            with trace("Daytona form-fill demo"):
                agent = Agent(
                    name="Form filler",
                    instructions=INSTRUCTIONS,
                    tools=[ComputerTool(computer=computer)],
                    model="gpt-5.4",
                )
                result = await Runner.run(agent, TASK, max_turns=50)
                print(result.final_output)
        finally:
            await sandbox.computer_use.recording.stop(recording.id)
```

## Verify the recording and clean up

Open `daytona-recording-*/form-fill.mp4` under the working directory and look for `Registration Complete!`. A model response alone cannot establish success. The script requests sandbox deletion even if upload, browser automation or recording fails. Verify deletion in Daytona after an interruption and remove local recordings when finished.

## Where to take this next

- **Other kinds of forms.** This pattern works for a test form you have permission to automate. Swap `form.html` for a different page, or drop the HTTP server and point the agent at an external URL.
- **Other backends.** `AsyncComputer` is the portable interface here. If you swap the adapter and the sandbox for a different CUA-capable desktop, the rest of the example stays the same.
- **Evals.** Verification can run inside the sandbox: compare the submitted payload against `APPLICANT_DATA` and you have a deterministic form-filling eval.

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/06e8eb7f290531f69c21ef2fee1648733d3cae63/examples/agents_sdk/computer_use_with_daytona/computer_use_with_daytona.ipynb).
