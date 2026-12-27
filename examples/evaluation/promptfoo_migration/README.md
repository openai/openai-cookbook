# Check a Promptfoo migration

Use the three fictional shipping requests in [verify.py](verify.py) to check a saved evaluation before you spend money rerunning it. This example uses Python 3.14's standard library and the [pinned Promptfoo install](../../agents_sdk/agent_improvement/package.json) shared with the agent improvement example. Use Node.js 24.15 or later in the 24.x series with npm.

## Start from the repository root

```bash
npm ci --prefix examples/agents_sdk/agent_improvement --ignore-scripts --include=dev --include=optional --no-audit --no-fund
cd examples/evaluation/promptfoo_migration
python -m unittest discover -s . -p test_migration.py -v
python verify.py --show-config
python verify.py
```

Expect `Replay matched all 3 saved grades (2 passed).` The saved answer for `move` uses the tracking label for an address change. Its failed assertion proves the grader can still reject a wrong answer. CI runs this replay without an API key.

## Compare with a live model

Inspect the suite with `python verify.py --live --show-config`. This prints the generated JSON and exits without making requests.

Set `OPENAI_API_KEY` in your shell and run `python verify.py --live` to repeat the replay and then evaluate three requests with `gpt-6-luna`. This costs money and retries may add charges. Only the live Promptfoo process receives the key. The script uses temporary reports, skips Promptfoo's results database, and prints summaries and the IDs of changed or still-failing cases.

An incomplete comparison means you should check the locked installation, the [case inventory and assertions](../moving-from-openai-evals-to-promptfoo.md), and, for a paid run, model access. A complete run with any failed live case also exits unsuccessfully. Review those results before changing your baseline.

The example uses fixed, trusted inputs and a single exact match grader. Review any configuration, templates, or providers you plan to run with credentials. Keep private evaluation data out of this example.

## Maintenance

This candidate supports [Migrate from OpenAI Evals](https://developers.openai.com/api/docs/guides/evals). A maintainer and review date still need confirmation before it can land. Repeat the tests and the live comparison after changes to the model, Promptfoo version, prompt, or cases. Update the expected grades only after checking each saved answer by hand.
