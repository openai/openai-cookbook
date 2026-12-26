# Build iterative repair loops with Codex

Updating a model name can leave a broken example behind. In the local scoring example below, the first repair replaces a command that names a retired model with two request bodies. The program runs, but a leftover placeholder still tells readers to edit a filename. A second repair uses the answers in the example and prints how many were correct.

Build a loop that makes that second repair possible. Codex reviews a Python example and selects an edit. Your program applies the edit, checks the output, and returns any remaining problems for the next pass. Once a case passes, the loop leaves it alone.

![Review a documentation example, apply a repair and send validation feedback to the next pass.](../../images/codex_iterative_repair_loop.png)

## Try the checks first

With Python 3.14, run the [offline tests](https://github.com/openai/openai-cookbook/blob/main/examples/codex/test_iterative_repair.py) from the repository root.

```bash
python3 examples/codex/test_iterative_repair.py -v
```

The tests use fixed review decisions and run the actual local checks. The three [input notebooks](https://github.com/openai/openai-cookbook/tree/main/examples/codex/data/docs) preserve intentionally outdated examples. The runner reads their code cells as data. You don't need a Jupyter kernel, API access, or extra Python packages.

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

On each pass, the runner verifies the input digest and rebuilds a script from the original cells plus the accepted edits. Codex can choose an operation. It can't supply the Python, a file path, or a shell command. This design works when you know which migrations you want to allow. For an unfamiliar failure, hand the example to a maintainer who can review a new operation and test it.

## Validate the result

The runner executes the script with an empty environment, checks the exit code and output, and lists any missing edits. Only then does a separate Codex invocation judge the API shapes, local setup and teaching purpose. The case passes only if every check passes and the judge lists no further work. If the judge rejects a fully edited example, the runner saves the record and stops for human review.

These checks exercise the examples locally. They don't establish whether an external vector database, a hosted model endpoint or a remote evaluation service will accept a request. The [README](https://github.com/openai/openai-cookbook/blob/main/examples/codex/iterative_repair/README.md) lists the CLI version, access requirements, costs and cleanup steps for the paid Codex run.

## Read the repair history

Follow the [live instructions](https://github.com/openai/openai-cookbook/blob/main/examples/codex/iterative_repair/README.md#run-with-codex) and open the `record.json` and `example.py` files for each pass. In one successful run, the search example passed first. The second pass finished scoring, and the third finished retrieval. That order reflects the number of edits in the fixtures. It doesn't measure Codex's general repair ability.

For another workflow, start with an outcome you can check outside the model. For example, when migrating a parser, compare the records it returns on a fixed input. Keep the original input, the repair decision and the result together so someone else can reproduce a failure.
