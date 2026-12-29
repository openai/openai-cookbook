# Verify an OpenAI Evals migration to Promptfoo

A shipping assistant passed two of three cases in a saved evaluation. Your new suite passes two out of two. Did the assistant improve, or did the hardest case disappear?

Replay the saved answers first. If you can reproduce each grade, run the same cases through the live model. That gives you two separate checks. The first tests your migration. The second tests your application.

The [OpenAI Evals API and dashboard shut down on November 30, 2026](https://developers.openai.com/api/docs/deprecations#2026-06-03-evals-platform). Start with prompts, cases, grader definitions, and results you saved in a repository or CI artifact. If you only have application requirements, write representative cases and establish a new baseline. You can't measure historical agreement without the old results.

## Recover a small evaluation

The [migration example](https://github.com/openai/openai-cookbook/tree/main/examples/evaluation/promptfoo_migration) includes an [inventory](https://github.com/openai/openai-cookbook/blob/main/examples/evaluation/promptfoo_migration/verify.py) with three fictional requests and one exact match grader. Each case has a stable ID.

| ID | Request | Expected | Saved answer | Saved grade |
| --- | --- | --- | --- | --- |
| `parcel` | Where is my package? | `TRACK` | `TRACK` | Pass |
| `refund` | How can I send this back? | `RETURN` | `RETURN` | Pass |
| `move` | Ship to my new apartment instead. | `ADDRESS` | `TRACK` | Fail |

Keep the failure. The saved answer for `move` uses the tracking label for an address change. A migration that turns every answer into a pass should fail this check.

## Replay the answers locally

From the root of an [OpenAI Cookbook checkout](https://github.com/openai/openai-cookbook), use Python 3.14 and Node.js 24.15 or later in the 24.x series with npm. The two evaluation examples share a pinned Promptfoo install. The replay needs no API key.

```bash
npm ci --prefix examples/agents_sdk/agent_improvement --ignore-scripts --include=dev --include=optional --no-audit --no-fund
cd examples/evaluation/promptfoo_migration
python verify.py --show-config
python verify.py
```

In the config, `echo` returns each saved answer. The `equals` assertion compares it with the expected label. The script checks the case ID, input, assertion, and grade for every result. Missing, duplicate, extra, and errored results stop the comparison. CI runs this replay without an API key. Expect this summary from `python verify.py`.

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

This example uses fixed, trusted inputs. Review any configuration, templates, or providers you plan to run with credentials. Keep private evaluation data out of this example.

To run the live suite, set `OPENAI_API_KEY` in your shell. Only the live Promptfoo process receives the key. The next command repeats the replay. If it succeeds, Promptfoo sends three fictional requests to `gpt-6-luna` through the Responses API. API charges apply, including any retries.

```bash
python verify.py --live
```

The script uses temporary reports and skips Promptfoo's results database. It prints a summary and the IDs of changed or still-failing cases. If `move` now passes, you'll see `move improved`. Any failed live case makes the script exit unsuccessfully, even if the total stays the same.

If the comparison is incomplete, check the Promptfoo installation, the [case inventory and assertions](#recover-a-small-evaluation), and, for a paid run, model access. Review the results before changing your baseline.

One changed label on a tiny fixture doesn't establish a quality trend. Compare prompt versions, models, and settings before attributing a change to your application.

## Map your own evaluation

1. Inventory every case and grader. If you had two graders per case, check both pairs of IDs for every case. Record any omissions and label partial runs before comparing totals.
2. Map the template to `prompts`, the model or application to `providers`, and each input to `tests[].vars`. Restore tool behavior and request settings where you can. Keep test answers out of the prompt.
3. Translate grading rules into [Promptfoo assertions](https://www.promptfoo.dev/docs/configuration/expected-outputs/). This example handles one exact string comparison. For similarity metrics or model judges, use human-reviewed examples near the decision boundary and inspect disagreements.
4. Keep passing and failing controls in CI. Recheck the migration when you change the grader, runner, or dataset. The [migration guide](https://developers.openai.com/api/docs/guides/evals) walks through rebuilding a suite, and you can [inspect the results in Promptfoo](https://developers.openai.com/api/docs/guides/promptfoo-evals).

## Run the tests

After the [local replay](#replay-the-answers-locally), run the tests from the same `promptfoo_migration` directory.

```bash
python -m unittest discover -s . -p test_migration.py -v
```

Look for `OK` at the end of the test run.

## Maintenance

This example accompanies [Migrate from OpenAI Evals](https://developers.openai.com/api/docs/guides/evals). Repeat the tests and the live comparison after changes to the model, Promptfoo version, prompt, or cases. Update the expected grades only after checking each saved answer by hand.
