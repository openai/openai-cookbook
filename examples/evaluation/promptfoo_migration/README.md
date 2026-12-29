# Verify an OpenAI Evals migration to Promptfoo

A shipping assistant passed two of three cases in a saved evaluation. Your new suite passes two out of two. Did the assistant improve, or did the hardest case disappear?

Replay the saved answers first. If you can reproduce each grade, run the same cases through the live model. That gives you two separate checks. The first tests your migration. The second tests your application.

The [OpenAI Evals API and dashboard shut down on November 30, 2026](https://developers.openai.com/api/docs/deprecations#2026-06-03-evals-platform). Start with prompts, cases, grader definitions, and results you saved in a repository or CI artifact. If you only have application requirements, write representative cases and establish a new baseline. You can't measure historical agreement without the old results.

## Recover a small evaluation

The [example inventory](https://github.com/openai/openai-cookbook/blob/main/examples/evaluation/promptfoo_migration/verify.py) has three fictional requests and one exact match grader. Each case has a stable ID.

| ID | Request | Expected | Saved answer | Saved grade |
| --- | --- | --- | --- | --- |
| `parcel` | Where is my package? | `TRACK` | `TRACK` | Pass |
| `refund` | How can I send this back? | `RETURN` | `RETURN` | Pass |
| `move` | Ship to my new apartment instead. | `ADDRESS` | `TRACK` | Fail |

Keep the failure. A migration that turns every answer into a pass should fail this check.

## Replay the answers locally

From the root of an [OpenAI Cookbook checkout](https://github.com/openai/openai-cookbook), use Python 3.14 and Node.js 24.15 or later in the 24.x series with npm. The two evaluation examples share a pinned Promptfoo install. The replay needs no API key.

```bash
npm ci --prefix examples/agents_sdk/agent_improvement --ignore-scripts --include=dev --include=optional --no-audit --no-fund
cd examples/evaluation/promptfoo_migration
python verify.py --show-config
python verify.py
```

In the config, `echo` returns each saved answer. The `equals` assertion compares it with the expected label. The script checks the case ID, input, assertion, and grade for every result. Missing, duplicate, extra, and errored results stop the comparison. Expect this summary.

```text
Replay matched all 3 saved grades (2 passed).
```

Try removing the last test from the list that `config` returns in a local copy of `verify.py`. Leave `CASES` intact. Run `python verify.py` again. Both remaining answers pass, but the script exits with an incomplete comparison. Restore the test before continuing.

## Compare a fresh run

Inspect the live suite without sending a request.

```bash
python verify.py --live --show-config
```

Look at the `move` case. The prompt uses only the request. The correct label stays in the assertion.

```json
{
  "metadata": {"case_id": "move"},
  "vars": {"request": "Ship to my new apartment instead."},
  "assert": [{"type": "equals", "value": "ADDRESS"}]
}
```

To run it, set `OPENAI_API_KEY` in your shell. The next command repeats the replay. If it succeeds, Promptfoo sends three fictional requests to `gpt-6-luna` through the Responses API. API charges apply, including any retries.

```bash
python verify.py --live
```

If `move` now passes, you'll see `move improved`. If another case breaks, the script names the regression and exits unsuccessfully, even if the total stays the same. One changed label on a tiny fixture doesn't establish a quality trend. Compare prompt versions, models, and settings before attributing a change to your application.

## Map your own evaluation

1. Inventory every case and grader. If you had two graders per case, check both pairs of IDs for every case. Record any omissions and label partial runs before comparing totals.
2. Map the template to `prompts`, the model or application to `providers`, and each input to `tests[].vars`. Restore tool behavior and request settings where you can. Keep test answers out of the prompt.
3. Translate grading rules into [Promptfoo assertions](https://www.promptfoo.dev/docs/configuration/expected-outputs/). This example handles one exact string comparison. For similarity metrics or model judges, use human-reviewed examples near the decision boundary and inspect disagreements.
4. Keep passing and failing controls in CI. Recheck the migration when you change the grader, runner, or dataset. The [migration guide](https://developers.openai.com/api/docs/guides/evals) walks through rebuilding a suite, and you can [inspect the results in Promptfoo](https://developers.openai.com/api/docs/guides/promptfoo-evals).

## Start from the repository root

Follow the [local replay](#replay-the-answers-locally) to install the pinned Promptfoo CLI and check the saved answers. Then run the tests from `examples/evaluation/promptfoo_migration`.

```bash
python -m unittest discover -s . -p test_migration.py -v
```

Expect `Replay matched all 3 saved grades (2 passed).` The saved answer for `move` uses the tracking label for an address change. Its failed assertion proves the grader can still reject a wrong answer. CI runs this replay without an API key.

## Compare with a live model

Inspect the suite with `python verify.py --live --show-config`. This prints the generated JSON and exits without making requests.

Set `OPENAI_API_KEY` in your shell and run `python verify.py --live` to repeat the replay and then evaluate three requests with `gpt-6-luna`. This costs money and retries may add charges. Only the live Promptfoo process receives the key. The script uses temporary reports, skips Promptfoo's results database, and prints summaries and the IDs of changed or still-failing cases.

An incomplete comparison means you should check the locked installation, the [case inventory and assertions](#recover-a-small-evaluation), and, for a paid run, model access. A complete run with any failed live case also exits unsuccessfully. Review those results before changing your baseline.

The example uses fixed, trusted inputs and a single exact match grader. Review any configuration, templates, or providers you plan to run with credentials. Keep private evaluation data out of this example.

## Maintenance

This candidate supports [Migrate from OpenAI Evals](https://developers.openai.com/api/docs/guides/evals). A maintainer and review date still need confirmation before it can land. Repeat the tests and the live comparison after changes to the model, Promptfoo version, prompt, or cases. Update the expected grades only after checking each saved answer by hand.
