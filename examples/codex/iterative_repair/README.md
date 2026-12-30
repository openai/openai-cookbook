# Build iterative repair loops with Codex

Updating a model name can leave a broken example behind. In the local scoring example below, the first repair replaces a command that names a retired model with two request bodies. The program runs, but a leftover placeholder still tells readers to edit a filename. A second repair uses the answers in the example and prints how many were correct.

Build a loop that makes that second repair possible. Codex reviews a Python example and selects an edit. Your program applies the edit, checks the output, and returns any remaining problems for the next pass. Once a case passes, the loop leaves it alone.

![Review a documentation example, apply a repair and send validation feedback to the next pass.](../../../images/codex_iterative_repair_loop.png)

## Try the checks first

Leave the three input files in place. The [repair example](https://github.com/openai/openai-cookbook/tree/main/examples/codex/iterative_repair) checks each file against its recorded hash before applying any edits.

With Python 3.14, run the [offline tests](https://github.com/openai/openai-cookbook/blob/main/examples/codex/test_iterative_repair.py) from the repository root.

```bash
python3 examples/codex/test_iterative_repair.py -v
```

The tests use fixed review decisions and run the actual local checks. The three [input notebooks](https://github.com/openai/openai-cookbook/tree/main/examples/codex/data/docs) preserve intentionally outdated examples. The runner reads their code cells as data. You don't need a Jupyter kernel, the Codex CLI, API access, or extra Python packages. A successful run ends in `OK`.

| Input | What needs repair | How to check the result |
| --- | --- | --- |
| Qdrant search | Switch the local search call to `query_points` and update the embedding model name. | The article on modern art ranks first with a score of 1.000. |
| SQL evaluation | Prepare Responses request bodies and score the two answers locally. | One answer matches its reference exactly. |
| Knowledge retrieval | Update the model and function tool, then show the result of a local lookup. | The summary names the paper and explains how PPO stabilizes updates. |

## Review one issue at a time

The [runner](https://github.com/openai/openai-cookbook/blob/main/examples/codex/iterative_repair/repair.py) asks [Codex in non-interactive mode](https://developers.openai.com/codex/non-interactive-mode) to inspect the current Python, prior edits, and failed checks. The output schema asks for a finding and the name of one edit. A typical choice for the scoring example looks like this.

```json
{
  "finding": "The example still tells the reader to run a legacy CLI command.",
  "edit": "eval_requests"
}
```

A schema constrains the answer's shape. It can't tell you whether an edit applies to this example. The runner checks the name against the case and rejects repeated edits. Each rejected choice costs one pass. The loop has a budget of three passes per case.

## Build a copy from reviewed operations

[The edit menu](https://github.com/openai/openai-cookbook/blob/main/examples/codex/iterative_repair/cases.py) defines each change in Python. For example, `eval_requests` builds one request body per SQL question. `score_locally` compares two fixed answers with the references. That exact comparison makes a useful regression check here. Equivalent SQL can have different spellings, so use a stronger grading method for a real benchmark.

The `score_locally` edit adds the scoring code below. The first SQL string matches its reference. The second, `SELECT 0`, gives the example a known failure.

```python
answers = ["SELECT Id FROM cars_data WHERE Horsepower > 100", "SELECT 0"]
correct = sum(
    answer == row["ideal"] for answer, row in zip(answers, eval_rows, strict=True)
)
print(f"{len(answers)} answers, {correct} correct")
```

On each pass, the runner verifies the input digest and rebuilds a script from the original cells plus the accepted edits. Codex can choose an operation. It can't supply the Python, a file path, or a shell command. This design works when you know which migrations you want to allow. For an unfamiliar failure, hand the example to a maintainer who can review a new operation and test it.

## Validate the result

The runner executes the script with an empty environment, checks the exit code and output, and lists any missing edits. Only then does a separate Codex invocation judge the API shapes, local setup and teaching purpose. The case passes only if every check passes and the judge lists no further work. If the judge rejects a fully edited example, the runner saves the record and stops for human review.

Replay both passes without calling Codex. From the repository root, run `cd examples/codex/iterative_repair` and start `python3`. The [offline test](https://github.com/openai/openai-cookbook/blob/main/examples/codex/test_iterative_repair.py) supplies a passing judgment. The runner still has to execute the repaired example before it can ask for that judgment.

```python
from unittest.mock import Mock

from cases import CASES
from repair import RUBRIC, validate

case = next(item for item in CASES if item.name == "getting_started_evals")
judge = Mock(return_value=dict.fromkeys(RUBRIC, True) | {"remaining": []})
edits = ["eval_requests"]
output, remaining = validate(case, edits, judge)
print(repr(output))
print(*remaining, sep="\n")
print("Judge calls", judge.call_count)
```

```text
''
Compare sample answers to the ideals without an external results file.
Expected output: 2 answers, 1 correct
Judge calls 0
```

The first pass prepares the requests, but the script prints nothing. Keep the first edit and add the local comparison. Run this in the same session.

```python
edits.append("score_locally")
output, remaining = validate(case, edits, judge)
print(output)
print("Remaining", remaining)
print("Judge calls", judge.call_count)
```

```text
2 answers, 1 correct
Remaining []
Judge calls 1
```

One wrong SQL answer is the expected result of this exercise. The repair passes because the example counts it correctly and the scripted judge accepts the changes. Exit Python and run `cd ../../..` to return to the repository root.

These checks exercise the examples locally. They don't establish whether an external vector database, a hosted model endpoint or a remote evaluation service will accept a request.

## Run with Codex

Run this step from the repository root. Use a trusted [Codex CLI](https://learn.chatgpt.com/docs/codex/cli) on your `PATH`. We tested CLI `0.180.0-alpha.5` on macOS with access to `gpt-6.3-astra`. Set `CODEX_API_KEY` in your environment, or use `OPENAI_API_KEY` if the first variable is unset. Keep keys out of command arguments and source control.

The live command sends public example code, findings and local check results to Codex. Expect API charges for up to 12 CLI invocations. A single invocation can use multiple API requests. The command writes scripts and records to a new local directory. Keep the records private and delete that directory when you're done. Choose a fresh path for another run.

```bash
python3 examples/codex/iterative_repair/repair.py --live --out repair-results
```

A run that picks the right edits on each pass prints the following progress.

```text
Pass 1: 1/3 passed
Pass 2: 2/3 passed
Pass 3: 3/3 passed
```

Open `repair-results/knowledge_retrieval/pass-3/record.json`. Look for `"passed": true`, an empty `remaining` list and the summary of the paper on PPO. Compare the adjacent `example.py` with earlier passes. The files show local examples of API shapes. They don't contact Qdrant, create evaluations, or request embeddings.

## Read the repair history

After the [live run](#run-with-codex), open the `record.json` and `example.py` files for each pass. In one successful run, the search example passed first. The second pass finished scoring, and the third finished retrieval. That order reflects the number of edits in the fixtures. It doesn't measure Codex's general repair ability.

For another workflow, start with an outcome you can check outside the model. For example, when migrating a parser, compare the records it returns on a fixed input. Keep the original input, the repair decision and the result together so someone else can reproduce a failure.

## Investigate an unfinished case

- For a missing answer, check the CLI version, model access and key. Use a fresh output directory after fixing the problem.
- If the runner reports a changed fixture, compare the file with the committed version. Review every cell before changing a digest in [cases.py](https://github.com/openai/openai-cookbook/blob/main/examples/codex/iterative_repair/cases.py).
- If the final judge requests another repair or three passes run out, inspect the last saved record and edit the reviewed operations. [repair.py](https://github.com/openai/openai-cookbook/blob/main/examples/codex/iterative_repair/repair.py) exits unsuccessfully so the caller can distinguish a handoff from a pass.

The runner sends only named edits to its local patching code. It checks fixture hashes and runs the resulting Python with an empty environment. Python's isolated mode still allows file and network access. Use only the bundled inputs and trusted operations. For arbitrary code, use a separate sandbox with resource and network limits.

Repeat the offline and paid checks when the CLI, model, edit menu or input fixtures change.
