# Computer use agents in Daytona sandboxes

A conference registration form mixes text fields, dropdowns and checkboxes. To complete it, an agent has to scroll through five sections, submit the form and find the confirmation screen.

The [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/) runs on your machine. A [Daytona](https://www.daytona.io/) sandbox hosts the form, the browser and the Linux desktop. The `DaytonaAsyncComputer` adapter sends keyboard and mouse actions to that desktop and returns screenshots to the agent.

[Watch the original form-filling recording](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/computer_use_with_daytona/registration.mp4).

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/computer_use_with_daytona/register.py).

```bash
cd examples/agents_sdk/computer_use_with_daytona
uv run --python 3.12 --locked register.py
```

The preview checks the bundled form and fictional applicant, then translates a keyboard shortcut without creating a desktop.

```text
Form and applicant loaded. Shortcut translation: ['control', 'down']
```

## Translate actions and return screenshots

The [computer use tool](https://developers.openai.com/api/docs/guides/tools-computer-use) passes keys in press order. For a shortcut, Daytona expects the primary key first and a list of modifiers second. Try the translation locally in the example environment.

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

## Define success for the form

`TASK` supplies the fictional applicant from `fake_applicant_data.txt`. The last two steps of `INSTRUCTIONS` give the agent an observable stopping condition.

```text
4. Click "Complete Registration".
5. When you see the "Registration Complete!" confirmation, take a screenshot
   and say DONE.
```

## Create a disposable desktop

Set `DAYTONA_API_KEY` and `OPENAI_API_KEY` in your environment. The live run creates a billed sandbox, sends screenshots to the model, records a trace and saves a video locally. Model calls also incur charges. Use only the supplied fictional data. Never put credentials or personal information into the form. Review the snapshot and network policy before running the example.

```bash
uv run --python 3.12 --locked register.py --live
```

## Serve the form inside the sandbox

The script starts a desktop from `daytonaio/sandbox:0.6.0` and uploads the bytes of `form.html` to `/home/daytona/form/index.html`. It binds the server to `127.0.0.1:8080` inside the sandbox. Redirecting output to `/tmp/httpd.log` lets `sandbox.process.exec` return while the server keeps running.

The script polls the server before starting the recording. Look for these lines in a live run.

```text
Form uploaded to /home/daytona/form/index.html
HTTP server started on port 8080
```

## Run the agent and stop the recording

Inside `fill_form`, the adapter starts the desktop processes. This excerpt shows how the script limits the agent to 50 turns and stops the recording if the run raises an exception.

```python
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

The full script also downloads the video in `finally` before leaving the desktop context. To diagnose an unexpected action, compare the recording with the matching run in the [traces dashboard](https://platform.openai.com/traces).

## Verify the recording and clean up

Open `daytona-recording-*/form-fill.mp4` under the working directory and look for `Registration Complete!`. A model response alone cannot establish success. The script requests sandbox deletion even if upload, browser automation or recording fails. Verify deletion in Daytona after an interruption and remove local recordings when finished.

For a stricter check, capture the submitted fields inside the sandbox and compare them with `APPLICANT_DATA`. A confirmation screen alone can’t tell you whether the agent selected the right conference sessions.

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/06e8eb7f290531f69c21ef2fee1648733d3cae63/examples/agents_sdk/computer_use_with_daytona/computer_use_with_daytona.ipynb).
