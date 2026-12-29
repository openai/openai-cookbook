# Context engineering for personalization with a travel agent

A traveler usually sits in the aisle but wants a window seat on the way to Paris. They also ask for a vegetarian meal. On the next trip, which choices should the agent remember?

Use the [OpenAI Agents SDK](https://developers.openai.com/api/docs/guides/agents/running-agents) to suggest a seat and a meal. Your application decides what to remember. In this example, the traveler confirms the meal for future trips and keeps the window seat for Paris only.

## Run the example

### Run locally

If you already have a checkout, run `cd examples/agents_sdk/context_personalization` from the repository root and skip to the test command.

You need Git, [uv](https://docs.astral.sh/uv/) and Python 3.14. The first run installs dependencies. The offline tests use a scripted model with the real SDK runner, so you can try the workflow without an API key.

```bash
git clone --depth 1 https://github.com/openai/openai-cookbook.git
cd openai-cookbook/examples/agents_sdk/context_personalization
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s . -p test_concierge.py -v
```

Look for `OK` at the end of the test run. You can inspect the inputs for all three trips below without making a live call.

The tests use a scripted model. The [running agents guide](https://developers.openai.com/api/docs/guides/agents/running-agents) explains how the SDK runs the concierge.

To try the live agent, set `OPENAI_API_KEY` in your shell using a secret manager. The following command sends synthetic travel requests to the OpenAI API and incurs usage charges for three model runs. It makes no bookings.

```bash
uv run --no-env-file --python 3.14 --locked python concierge.py --live
```

The script checks the suggestions against these expected results.

| Trip | Seat | Meal | Why |
| --- | --- | --- | --- |
| Paris | Window | Vegetarian | The trip changes the seat. The current request changes the meal. |
| Rome | Aisle | Vegetarian | The traveler saved the meal. The window seat applied only to Paris. |
| Lima | No preference | No preference | The traveler cleared their saved choices before this trip. |

The demo prints these values and exits with an error if any value differs.

```text
Paris {"seat":"window","meal":"vegetarian"}
Rome {"seat":"aisle","meal":"vegetarian"}
Lima {"seat":null,"meal":null}
```

## Choose what to remember

For a seat and a meal, a structured profile is enough. You can update either preference or clear the whole profile. Passing `None` for a field leaves its saved value unchanged. A transcript also includes incidental requests and old choices, so replaying it on every trip can bring back preferences the traveler has changed.

Keep the trip separate from the profile. That way, you can drop temporary choices when the trip ends, even if the conversation stretches across many turns.

## Decide what the agent sees

Open [concierge.py](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/context_personalization/concierge.py) and follow `demo()`. The sample keeps a small profile in memory across trips in the same process. It starts empty each time you run the script.

1. **Set the defaults.** The application creates a `Traveler` and records two explicit settings, an aisle seat and a standard meal. `Preferences` limits each field to known choices or `None`.
2. **Apply a temporary change.** A `Trip` carries its own overrides. Before each request, `with_updates()` copies the saved values and replaces only the fields specified for that trip. The original profile stays intact.
3. **Handle the latest request.** `Trip.suggest()` passes the effective defaults and current request as JSON in the user input. The instructions tell the agent to prioritize explicit requests, so a vegetarian meal takes precedence over the standard meal. The model returns a structured suggestion. It has no tool that can edit the profile.

The key step in `concierge.py` comes just before the model call. `Trip.suggest()` builds the defaults for each request, so a change to the profile takes effect on the next request.

```python
async def suggest(self, request: str, *, model: str | Model = MODEL) -> Preferences:
    defaults = self.traveler.saved.with_updates(self.overrides)
    agent = Agent(
        name="Travel concierge",
        model=model,
        model_settings=ModelSettings(store=False),
        instructions=(
            "Suggest a seat and meal. Use the traveler's explicit choices in "
            "the current request first, then the supplied defaults. Return null "
            "for an unspecified choice. Do not infer preferences from the destination."
        ),
        output_type=Preferences,
    )
    # Send only this trip's effective choices. Never put user text in instructions.
    result = await Runner.run(
        agent,
        input=json.dumps({"defaults": defaults.model_dump(), "request": request}),
        run_config=RunConfig(tracing_disabled=True),
        max_turns=1,
    )
    return result.final_output_as(Preferences, raise_if_incorrect_type=True)
```

Follow the Paris trip in one Python session. From the example directory, run `uv run --no-env-file --python 3.14 --locked python`. Start with the traveler’s profile and add a seat preference for this trip.

```python
import asyncio

from concierge import Preferences, Traveler, Trip
from test_concierge import ScriptedModel

traveler = Traveler()
traveler.remember(Preferences(seat="aisle", meal="standard"))
paris = Trip(traveler, overrides=Preferences(seat="window"))
```

Use the scripted reply from the offline test so you can inspect the request before saving anything.

```python
model = ScriptedModel('{"seat":"window","meal":"vegetarian"}')
first = asyncio.run(paris.suggest("I'd like a vegetarian meal for Paris.", model=model))
print(model.payload(0))
print("Paris suggestion", first.model_dump())
print("Saved profile", traveler.saved.model_dump())
```

```text
{'defaults': {'seat': 'window', 'meal': 'standard'}, 'request': "I'd like a vegetarian meal for Paris."}
Paris suggestion {'seat': 'window', 'meal': 'vegetarian'}
Saved profile {'seat': 'aisle', 'meal': 'standard'}
```

The window seat is already in the defaults sent to the agent. The vegetarian meal appears in the request. Neither has changed the saved profile.

The distinction matters when a request is ambiguous. If a traveler says “vegetarian, please,” you can honor that choice now and ask separately whether to remember it.

## Save only what the traveler confirms

The demo simulates a settings screen. After Paris, the traveler selects the meal alone for future trips.

```python
traveler.remember(Preferences(meal="vegetarian"))
```

Saving the entire Paris suggestion would also carry the window seat into Rome. Applying only the confirmed field preserves the usual aisle seat. A new trip starts without overrides. Calling `traveler.forget()` clears both saved fields. It leaves any separate, active trip overrides alone.

Continue in the same session. For Rome and Lima, inspect the defaults the runner actually sent. Clear the profile between trips.

```python
model = ScriptedModel(
    '{"seat":"aisle","meal":"vegetarian"}', '{"seat":null,"meal":null}'
)
rome = asyncio.run(
    Trip(traveler).suggest("Use my usual choices for Rome.", model=model)
)
traveler.forget()
lima = asyncio.run(
    Trip(traveler).suggest("Use my usual choices for Lima.", model=model)
)
print("Rome", model.payload(0)["defaults"])
print("Lima", model.payload(1)["defaults"])
```

```text
Rome {'seat': 'aisle', 'meal': 'vegetarian'}
Lima {'seat': None, 'meal': None}
```

## Check the boundaries

Try changing the Paris override in `demo()` and running the offline tests again. The test checks the defaults sent to the model on each trip, so it can catch an incorrect input even if the scripted model returns the expected answer.

The [tests](https://github.com/openai/openai-cookbook/blob/main/examples/agents_sdk/context_personalization/test_concierge.py) also cover malformed responses, attempts to change saved choices through a prompt, corrections, and separate traveler profiles. A valid suggestion can still be wrong. Confirm any consequential action with the traveler.

For a persistent service, look up the profile using the authenticated account on the server. Keep one traveler's data out of another's session. Give people a way to inspect, correct and delete saved preferences. Define how deletion works for existing sessions, backups and logs. This demo disables SDK tracing and sets `store=False` for model responses. It does not implement a database, authentication or a retention policy.

## Check changes

Run the offline tests above and these checks from the example directory.

```bash
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../ci --locked ruff format --check .
```

This example covers the Python Agents SDK. There is no TypeScript companion yet. A maintainer still needs to accept ownership. The proposed next review is January 22, 2027, or sooner if the SDK or model changes.
