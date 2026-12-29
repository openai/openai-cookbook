# Repository Guidelines

## Contributing to the Cookbook

Only repository collaborators can open pull requests against `openai/openai-cookbook`. If the user isn't a collaborator, help them [choose an issue form](CONTRIBUTING.md#choose-an-issue-form) to report a problem, ask about an example, or propose a recipe. Keep suspected vulnerabilities private and follow [SECURITY.md](SECURITY.md).

Base [problem reports](CONTRIBUTING.md#report-a-problem) on what the user personally encountered and how it affected their work. Don't file issues from automated scans alone or use issues to request that maintainers cherry-pick a patch.

## Project Structure & Module Organization

**Do not add new Jupyter notebooks (`.ipynb`) or register notebooks for publication.** Write Cookbook walkthroughs in Markdown (`.md`) or MDX (`.mdx`). Keep runnable code in standalone source files alongside the guide, as in [Replay an agent evaluation](examples/agents_sdk/agent_improvement/README.md). Link to the code and show the offline command and expected result so readers can run the example without Jupyter.

Group example guides, source files, tests, and related assets under `examples/<topic>/` (for example, `examples/agents_sdk/`). Narrative guides and long-form docs live in `articles/`, and shared diagrams or screenshots belong in `images/`. Keep large datasets outside the repo and document how to fetch them in the guide.

## Build, Test, and Development Commands

Follow the [contributor guide](CONTRIBUTING.md#prepare-and-validate-your-change) for Python setup. Use uv for Python versions, environments, dependencies, builds, and audits. Use Ruff for linting and formatting and ty for type checking.

- Keep examples independent. Use the example's working directory, Python version, and documented development dependencies. Use `--locked` for projects with a committed `uv.lock`. Preserve inline dependencies in standalone scripts.
- Run [repository checks](CONTRIBUTING.md#check-the-repository) from the root with `uv run --project ci --locked`. Use the Ruff version in `ci/uv.lock` for examples without their own linter. Keep the flags in example READMEs consistent with [CI](.github/scripts/test_examples.sh). Avoid repeating tool version pins in prose.
- When maintaining an existing notebook, use the documented kernel and target it with `uv pip install --python` and `sys.executable`. Validate changed notebooks from the root with `uv run --project ci --locked python .github/scripts/check_notebooks.py`.

### Python and Node.js dependency versions

For projects with a lockfile, [declare compatible ranges](CONTRIBUTING.md#choose-dependency-versions) in the manifest and commit the lockfile with the exact versions you tested.

| Release | Allow | Python (`pyproject.toml`) | Node.js (`package.json`) |
| --- | --- | --- | --- |
| Stable (1.0 and later) | Minor and patch updates | `>=1.2.3,<2` | `^1.2.3` |
| Before 1.0 | Patch updates | `>=0.2.3,<0.3` | `^0.2.3` |
| Special case for `0.0.x` | Patch updates | `>=0.0.3,<0.1` | `~0.0.3` |

- For routine updates within the range, change only the lockfile. Raise the minimum for a required feature or security fix. Explain any narrower range or exact pin.
- Update the lockfile with the example's package manager and check the diff for unrelated upgrades. Verify with `uv lock --check`, `npm ci`, or `pnpm install --frozen-lockfile`, then run the example's offline tests.

### Python examples with browser frontends

- For a Python sample that serves a web UI, prefer FastAPI and a sibling `frontend/` project with Vite, strict TypeScript, and ES modules. Keep the frontend package manifest, lockfile, and tests there. Use Vite's development proxy for local API requests.
- Serve the production build with [FastAPI's `app.frontend()`](https://fastapi.tiangolo.com/tutorial/frontend/). Mount only built frontend files. Keep credentials, private data, and run artifacts outside the static directory.
- Keep generated JavaScript and build directories out of Git. Document the build, type-check the frontend in CI, and package the built assets when distributing Python wheels. Preserve standalone exports where supported and test them without a server or network.

## Coding Style & Naming Conventions

Write Python to PEP 8 with four-space indentation, descriptive variable names, and concise docstrings that explain API usage choices. Prefer numbered steps for multi-part workflows. Read secrets from environment variables such as `OPENAI_API_KEY`. Never hard-code keys in examples.

## Testing Guidelines

Run the offline command in the guide and check the result against the documented output. Include repeatable offline tests for Python utilities. Mock external services or gate them behind explicit opt-in flags. Report what you ran and any checks you skipped.

If you change executable code in an existing notebook, run it top to bottom with live steps disabled and clear execution counts. Preserve code and outputs for editorial changes.

## Commit & Pull Request Guidelines

When preparing a pull request for a [repository collaborator](CONTRIBUTING.md#for-repository-collaborators), link any related issue. For a new example or guide, complete the [Cookbook submission checklist](CONTRIBUTING.md#before-opening-a-pr-for-a-new-cookbook) first.

Before a pull request is merged, run the repository's `docs-editor` skill on every changed article, Markdown or MDX file, and notebook Markdown cell. For editorial notebook changes, preserve code cells, outputs, execution counts, attachments, cell order, and metadata. Fix safe issues, rerun the relevant checks, and resolve or explicitly document all remaining P0 and P1 findings in the pull request.

## Metadata & Publication Workflow

When you add a runnable example to an existing Cookbook article or guide, update that page with the implementation choices, a link to the code, an offline command and the expected result. Keep detailed setup, testing and maintenance instructions in the example README. Only register the README as a separate page in `registry.yaml` if it teaches a distinct task that readers can follow independently.

For new or relocated content on the [Cookbook site](https://developers.openai.com/cookbook), point `path` in `registry.yaml` at the Markdown or MDX guide and check the date and tags. If the guide also appears in `.github/sample-catalog.json`, use the same guide path for `entry` and the runnable source file for `source`.

Add new author profiles to `authors.yaml` and coordinate author slugs to avoid duplicates. Run `uv run --project ci --locked python .github/scripts/check_registry.py` to validate publication metadata before submitting.

### Cookbook links

- Check new and changed links. When you move or delete a file, check the pages that link to it. Follow redirects and fix 404s before publishing.
- In published guides, link once to the example directory on GitHub. Keep setup commands, inline examples, and expected output in the guide. Follow the [publication guidelines](CONTRIBUTING.md#place-and-publish-content) for dependency manifests and lockfiles.
- In current recipes, use relative paths for companion files or link to `openai/openai-cookbook` on `main`. Use an explicit full commit SHA when readers need a specific revision.
- Check the HTML and Markdown on the developers site. Links to Cookbook files, directories, raw downloads, and Colab notebooks should use the full 40-character commit SHA the site imported from `main`. Preserve intentional historical pins.
- For archived recipes, verify the exact path and capitalization at the archive snapshot's SHA. If the file was already gone, pin the last commit that contained it. Keep the snapshot intact and correct stale destinations in the site's Cookbook import policy.

## Review Guidelines

These are considered priority 0 issues for this repo, in addition to the normal priority for possible issues.
- Request changes if a PR adds a new `.ipynb` file or registers a notebook. Ask for a Markdown or MDX guide and a standalone runnable example.
- Verify file and function names follow the repo's naming conventions and clearly describe their purpose.
- Scan prose and Markdown for typos, broken links, and inconsistent formatting before approving.
- Check that code identifiers remain descriptive (no leftover placeholder names) and that repeated values are factored into constants when practical.
- Ensure examples document any required environment variables and never hard-code secrets or keys.
- Confirm metadata files (`registry.yaml`, `authors.yaml`) stay in sync with new or relocated content.

## Recent Learnings

- Deactivate unrelated virtual environments before running checks. The repository tools use `ci/.venv`. Projects with their own lockfiles use separate environments.
- **Realtime eval shared imports can resolve the wrong module under pytest** -> Add `shared/__init__.py` and ensure tests prepend `examples/evals/realtime_evals` to `sys.path` before importing `shared.*` -> Prevents collection failures caused by unrelated installed packages named `shared`.
- **Run-level grades can be overweighted by long simulations** -> Store turn-level grades on the matching turn and trace-level grades on one row per simulation instead of copying them onto every row -> Keeps `results.csv` row semantics intact and prevents summary means from favoring longer conversations.
- **Synthetic-audio scaffold requests can pick the wrong harness** -> Default unspecified synthetic-audio evals to `crawl` text-to-TTS and reserve `walk` for replay-specific audio traits like noise, telephony artifacts, or speaker characteristics -> Keeps new realtime evals on the simplest harness unless audio realism is itself under test.
- **Task-specific single-turn grading can outgrow the shared crawl schema** -> Keep the shared crawl harness for realtime execution, then add eval-local wrapper scripts that post-grade domain-specific quality and overwrite `results.csv` while preserving `results_base.csv` -> Avoids forking the harness when a use case needs richer grading than tool-call correctness.
- **Synthetic learner audio can sound like eval scaffolding** -> Write `user_text` as a realistic in-app learner request and keep evaluation rules in metadata plus the system prompt -> Produces audio inputs that match the product surface instead of teaching the model the grading rubric through the spoken prompt.
