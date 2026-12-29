# Contributing to the Cookbook

We welcome [GitHub issues](https://github.com/openai/openai-cookbook/issues/new/choose) about Cookbook examples, guides, and the site. **Only repository collaborators can open pull requests**, including for documentation fixes.

See the [collaborator guidelines](#for-repository-collaborators) for changes submitted by pull request. We review contributions as time allows and can't guarantee a review or merge.

## Choose an issue form

- [Report a problem](https://github.com/openai/openai-cookbook/issues/new?template=problem-report.yml) you encountered with a recipe or the Cookbook site. You can suggest a correction in the report.
- [Ask a question about a specific example](https://github.com/openai/openai-cookbook/issues/new?template=get-help.yml) and link to the step you need help with. For general API or account questions, [find the right place for help](#find-the-right-place-for-help).
- [Propose a new recipe or improvement](https://github.com/openai/openai-cookbook/issues/new?template=feature_request.yml). Describe your use case and what readers would learn beyond the existing examples. Maintainers handle the internal review.

**Report suspected vulnerabilities privately** by following [SECURITY.md](SECURITY.md). Keep security details out of public issues and pull requests.

## Report a problem

We welcome firsthand reports from readers and developers, including people following a guide or trying an example offline. Search [existing issues](https://github.com/openai/openai-cookbook/issues?q=is%3Aissue) first. If someone has reported the same problem, add any new details there.

1. Link to the page or file and identify the section, notebook cell, or command.
2. Describe what you were trying to do and how you first noticed the problem.
3. Explain what you expected, what happened instead, and how it affected your work.
4. Share the shortest steps that show the problem. For a broken link or unclear instruction, point to the exact text. You don't need to make a paid API call or prepare a patch.

Use synthetic data. Remove credentials, personal information, and private logs from reports, screenshots, and notebook output.

You can use AI tools to investigate a problem or write a report. Review the report yourself and describe what you observed before you started debugging. A mock or a failing test can help reproduce the problem.

Please don't submit unsolicited code audits, findings based solely on automated or AI-driven scans, or hypothetical edge cases you haven't encountered. Maintainers may close these reports without investigation or further comment. Repeatedly ignoring these guidelines may lead to restrictions on participation.

## For repository collaborators

Search existing issues and pull requests first. For a focused correction to existing content, you can [open a pull request](#open-a-pull-request) directly and link any related issue. For a new recipe, start with the proposal review below.

### Before opening a PR for a new Cookbook

1. Share the proposal in the Cookbook maintainers' review channel on Slack. Describe the use case and what readers will learn beyond existing examples. If you can't access that channel, open or reuse a [feature request](https://github.com/openai/openai-cookbook/issues/new?template=feature_request.yml) and wait for a maintainer to confirm they shared the proposal.
2. List each credited author's Cookbook ID under `authors` in [`registry.yaml`](registry.yaml). Check that each author has a profile with a working picture. To add or update a Cookbook profile, set `name`, `website`, and `avatar` under the same ID in [`authors.yaml`](authors.yaml). If the site manages that profile, ask a site maintainer to update it.
3. Confirm with each author whether the OpenAI employee badge should appear. Ask a site maintainer to verify eligibility and make any badge changes. Keep private review links and verification details out of public issues and PRs.
4. [Choose a tag](#choose-cookbook-tags) for the OpenAI capability the recipe teaches.

Ask the relevant product or partner team to review the draft when applicable. The finished Cookbook requires Developer Experience approval before publication.

### Maintain a runnable sample

For a new sample or a substantial rewrite, include the following in your
proposal and README. A focused correction to an existing example can stay
focused on the problem it fixes.

1. **Owner.** Name the maintainer or team that agreed to review changes and fix regressions. Ask before naming someone. Author credit alone doesn't imply ownership.
2. **Models and tests.** Use a supported model for the task and check the [shutdown dates](https://developers.openai.com/api/docs/deprecations). Include a repeatable offline test of the result and a failure case. Document how to run any live checks separately.
3. **Purpose.** Link to the [developer guide](https://developers.openai.com/) the sample supports. Say what the reader can do after running it and why they need this example.
4. **One source.** Keep runnable code in standalone source files and link to them from the walkthrough. Readers and CI should be able to run the same example without Jupyter.
5. **Reproducibility.** List the required runtimes and tools. Show a command that works from a clean checkout and describe the expected output.
6. **Safe defaults.** Use synthetic or public data and environment variables for secrets. Make paid calls and external writes explicit opt-ins. Explain costs, permissions and cleanup before the first live command.
7. **Simplicity.** Keep only the dependencies and setup the example needs. Prefer a short working path through the task.
8. **Public access.** Make code, tests and fixtures available to readers. Document any service access they need and provide an offline path when possible.
9. **Lifecycle.** Say when the owner will check the example again. Recheck on SDK or model changes. If maintenance stops, identify a replacement and update incoming links.
10. **Language coverage.** For each language the guide promises, cover the same task and expected outcome. Document gaps when an SDK or runtime lacks a feature.

Run the documented commands in a fresh environment before submitting. Report
which checks passed and which you skipped. Keep keys, private data and raw
service logs out of the pull request.

### Place and publish content

- Write walkthroughs in Markdown (`.md`) or MDX (`.mdx`). Do not add new Jupyter notebooks (`.ipynb`) or register notebooks for publication.
- Put the guide, runnable source files, tests, and related assets in `examples/<topic>/`. See [Replay an agent evaluation](examples/agents_sdk/agent_improvement/README.md) for an example. Put long-form guides in `articles/` and shared diagrams or screenshots in `images/`.
- Link once to the example directory on GitHub. Keep setup commands, useful code snippets, and expected output in the walkthrough. Leave dependency manifests and lockfiles such as `pyproject.toml`, `uv.lock`, `package.json`, and `package-lock.json` in the repository. Don't publish them on the Cookbook site, link to them individually, or copy their version pins into the guide.
- Add an entry to [`registry.yaml`](registry.yaml) for new or relocated content on the [Cookbook site](https://developers.openai.com/cookbook). Set `path` to the Markdown or MDX guide. Include `title`, `slug`, `tags`, `authors`, a description, and the publication date.
- If the guide also appears in the [sample catalog](.github/sample-catalog.json), set `entry` to the guide path and `source` to the runnable source file.
- Keep large datasets outside the repository and explain how readers can obtain them.

#### Choose Cookbook tags

Choose at least one registry tag for the capability the recipe teaches. The table groups tags by [Cookbook homepage topic](https://developers.openai.com/cookbook). For a recipe about embedding long inputs with `tiktoken`, use the `embeddings` tag and mention the library in the title or description.

| Homepage topic | Registry tags |
| --- | --- |
| Agents | `agents`, `agents-api`, `agents-sdk`, `agentkit`, `workspace-agents` |
| Agents API | `agents-api` |
| Audio | `audio`, `speech`, `speech-to-text`, `transcription`, `realtime` |
| ChatGPT | `chatgpt`, `gpt-actions-library`, `workspace-agents` |
| Codex | `codex` |
| Evals | `evals` |
| Fine-tuning | `fine-tuning`, `gpt-oss-fine-tuning`, `reinforcement-learning` |
| Guardrails | `guardrails`, `moderation` |
| Images | `images`, `image-generation` |
| Multimodal | `multimodal`, `images`, `vision`, `audio`, `speech`, `sora` |
| Open models | `open-models`, `gpt-oss`, `harmony` |
| Optimization | `fine-tuning`, `prompt-optimization`, `prompt-caching`, `latency`, `cost-api`, `usage-api`, `cost-management`, `batch` |
| Responses | `responses` |
| Retrieval | `retrieval`, `rag`, `embeddings` |
| Security | `security` |
| Sign-in with ChatGPT | `sign-in-with-chatgpt` |
| Text | `completions`, `prompt`, `prompt-engineering`, `structured-outputs`, `reasoning` |
| Tool use | `functions`, `mcp`, `tool calling` |

If no tag fits, explain the gap in the PR and suggest a tag and the homepage topic where readers would look for it. Maintainers update this table when a topic's tags change.

### Prepare and validate your change

Use [uv](https://docs.astral.sh/uv/getting-started/installation/) for Python versions, environments, dependencies, builds, and audits. Use [Ruff](https://docs.astral.sh/ruff/) for linting and formatting and [ty](https://docs.astral.sh/ty/) for type checking. The [example workflow](.github/workflows/test-examples.yml) pins the uv version used in CI.

#### Choose dependency versions

For projects with a lockfile, declare compatible versions in `pyproject.toml` or `package.json` and commit the lockfile with the exact versions you tested.

- For stable releases, allow minor and patch updates. Use `>=1.2.3,<2` in Python and `^1.2.3` in Node.js.
- Before 1.0, allow patch updates within the current minor release. For example, use `>=0.2.3,<0.3` in Python and `^0.2.3` in Node.js.

Use a narrower range or an exact version when compatibility requires it. For example, the Cloudflare sandbox SDK must match the Docker image that supplies its shim.

#### Run an example

Start in the example directory and check its README for the supported Python version, required services, and test commands. Each example manages its own environment. For a new example with multiple scripts that share dependencies, commit a `pyproject.toml` and its `uv.lock`. Run `uv lock` in that directory after changing dependencies.

| If the example has | How to run it |
| --- | --- |
| A script with inline dependencies | Run `uv run script.py` with the script's filename. |
| A `pyproject.toml` and committed `uv.lock` | Run `uv sync --locked` and use `uv run --locked` for project commands. Include the example's documented development group or extra for checks. |
| A `pyproject.toml` without a committed lockfile | Use `uv run` with the example's documented command. |
| Only standard-library imports | Run the script with Python or use `uv run --no-project script.py`. |

Development groups and optional extras use different flags. The [realtime evals project](examples/evals/realtime_evals/README.md#test-and-visualize-locally) uses `uv run --locked --group dev ty check`. The [AWS runtime](examples/partners/AWS/chatgpt_agents_sdk_aws_agentcore_cookbook/README.md) uses `uv run --locked --extra dev ty check` from its `runtime-agent` directory.

Run the documented offline tests and include a repeatable check for new utilities. Report any checks you skipped.

### Maintain an existing notebook

For the remaining notebooks, follow the example's kernel instructions. If none are provided, run `uv run --with jupyterlab jupyter lab` from the repository root. When a notebook installs packages, target its running kernel. For example, this cell installs the OpenAI SDK into the kernel's environment.

```python
import subprocess
import sys

subprocess.run(["uv", "pip", "install", "--python", sys.executable, "openai"], check=True)
```

For executable notebook changes, run the notebook from top to bottom with live steps disabled and clear execution counts before committing. For prose-only edits, preserve code, outputs, and execution counts.

#### Check the repository

The [shared tools](ci/pyproject.toml) use Python 3.12 or later and a [separate lockfile](ci/uv.lock). Run these commands from the repository root. Deactivate any unrelated virtual environment first.

After editing publication metadata, moving a published file, or deleting one, validate `registry.yaml` and `authors.yaml`. The check reports schema errors, missing files, duplicate paths, and conflicting slugs or redirects.

```bash
uv run --project ci --locked python .github/scripts/check_registry.py
```

For changed notebooks, check the file structure against `origin/main`.

```bash
uv run --project ci --locked python .github/scripts/check_notebooks.py
```

For changes to repository scripts, run the same lint, formatting, type, and unit checks used by CI.

```bash
uv run --project ci --locked ruff check .github/scripts
uv run --project ci --locked ruff format --check .github/scripts
uv run --project ci --locked ty check .github/scripts
uv run --project ci --locked python -m unittest discover -s .github/scripts
uv run --project ci --locked python -m unittest discover -s .github/scripts/tests
```

Omit `--check` from `ruff format` to apply formatting. For examples with their own tools, use their documented commands. Otherwise, use the shared Ruff version and the example's flags from the [offline test script](.github/scripts/test_examples.sh). In an example README, make the path to `ci` relative to the stated working directory. The `--project` option selects the tools and leaves the working directory unchanged.

Review changed prose, code, links, and output for accuracy. Check that paths in `registry.yaml` resolve if you added or moved published content.

Label each opening code fence with its language. For command examples, state
the working directory or show how to get there from the repository root. Use
`bash` for Bash commands and put plain output in a separate `text` block so
readers can copy the commands on their own.

Read credentials from environment variables such as `OPENAI_API_KEY`. Never commit API keys, tokens, or other secrets. List required variables and setup steps in the example. If an example calls an external service, explain the dependency and any credentials or cost involved. Mock responses or make live calls clearly opt-in where practical.

### Open a pull request

Only repository collaborators can open pull requests. If you don't have collaborator access, [choose an issue form](#choose-an-issue-form) to share your feedback.

Use the [pull request template](.github/pull_request_template.md) to explain what changed and why. Include the validation you ran, link related issues, and add screenshots or output snippets when they help reviewers check the result.

#### Rubric

- **Relevance:** The recipe teaches readers how to use an OpenAI capability in their own projects.
- **Uniqueness:** Search related Cookbook examples and documentation to verify that the recipe teaches something new.
- **Spelling and grammar:** Free of distracting errors.
- **Clarity:** Organized and understandable.
- **Correctness:** Claims and code have been checked; code runs as described.
- **Completeness:** Includes the context, references, and citations readers need.

Reviewers rate each area from 1 to 4. A submission needs at least 3 in every area to be accepted. Maintainers may ask for revisions.

## Find the right place for help

- **Cookbook examples or site:** Use a [Cookbook issue](https://github.com/openai/openai-cookbook/issues/new/choose) for a specific problem or a narrow question about an example.
- **OpenAI API usage:** Start with the [API documentation](https://developers.openai.com/api/docs); use the [developer community](https://community.openai.com/) for general questions. The Cookbook issue tracker is for problems with Cookbook content.
- **Codex:** For Codex CLI problems or feature requests, use the [Codex repository](https://github.com/openai/codex/issues). For other Codex support, use the [OpenAI Help Center](https://help.openai.com/).
- **OpenAI account or billing:** Use the [OpenAI Help Center](https://help.openai.com/).
- **Third-party service or library:** Report a problem with that integration to its maintainer. If a Cookbook example uses it incorrectly, identify the example in a Cookbook problem report.
