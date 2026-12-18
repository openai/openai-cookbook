The [OpenAI Evals API and dashboard shut down on November 30, 2026](https://developers.openai.com/api/docs/guides/evals). OpenAI recommends [Promptfoo](https://www.promptfoo.dev/) for continuing and extending your evaluation workflows.

Promptfoo is an open-source CLI and library for evaluating and red-teaming AI apps and agents. It gives you a more flexible way to run, maintain, and extend your evals locally or in CI.

## What Changes When You Move to Promptfoo

Both workflows use the same core building blocks: test data, prompts, providers/models, and criteria for scoring outputs. When you recreate an evaluation in Promptfoo, map these pieces into a portable configuration so you can continue testing the same behavior.

OpenAI Evals used the OpenAI Platform dashboard to manage evaluations, runs, results, and datasets. Promptfoo uses a portable configuration file and CLI workflow. You can keep evaluations alongside your application code, run them locally or in CI, and adapt them as your testing needs evolve.

| OpenAI Evals (retired) | Promptfoo |
| --- | --- |
| Evaluations and results were managed in the OpenAI Platform dashboard. | Evaluations are defined in a config file and run with the CLI or in CI. |
| Graders were configured as testing criteria in an eval. | Grading behavior is configured as assertions and metrics. |
| Runs were tied to the Platform evaluation workflow. | Runs can be integrated into development, testing, and deployment workflows. |
| Dataset review and prompt iteration were managed in the Platform. | Provider selection and evaluation customization are managed in Promptfoo. |

Promptfoo does not simply reproduce the OpenAI Evals interface in another tool. It provides a more portable, code-oriented workflow for maintaining, running, and extending evaluations over time.

## Migrate an Evaluation to Promptfoo

This guide covers manually recreating an evaluation in Promptfoo. You don't need access to the retired dashboard or API.

### Before You Start

- [Install Promptfoo](https://www.promptfoo.dev/docs/installation/).
- Prompts, test cases, grading criteria, or results you've saved from your old evaluation. Check your repository, local files, or CI artifacts. If you don't have those materials, write representative cases and expected outcomes from your application's requirements.
- An API key for the model provider used in your eval, such as `OPENAI_API_KEY`.

### Create a Promptfoo Configuration

Recreate your evaluation's prompts, provider, test cases, and assertions in a `promptfooconfig.yaml` file. See [Configure evaluations in Promptfoo](https://www.promptfoo.dev/docs/configuration/guide/) for the configuration format.

### Run a Manually Recreated Evaluation in Promptfoo

Run a fresh evaluation and open the results viewer:

```bash
promptfoo eval -c promptfooconfig.yaml --no-cache
promptfoo view
```

`eval` creates a new Promptfoo evaluation run, while `view` opens its results locally. This new run is separate from any previously completed OpenAI Evals runs.

If you modify the configuration or encounter a configuration error, validate it before retrying:

```bash
promptfoo validate config -c promptfooconfig.yaml
```

![Promptfoo results view after running the recreated evaluation](/images/promptfoo-custom-example-view.png)

### Verify the Migrated Evaluation

After your first Promptfoo run, review the results to confirm that the evaluation behaves as expected. Compare the recreated prompts, assertions, and outputs before using the eval in an ongoing workflow.

Similarity-based scoring may not produce identical numerical results across systems. Any manually recreated grader, especially an LLM-as-a-judge grader, should be validated before you rely on it for regression decisions.

### Cases That Require Manual Setup

Some evaluations may require additional setup in Promptfoo.

| Situation | What to do |
| --- | --- |
| A grader needs to be recreated. | Recreate it as a Promptfoo assertion and verify its behavior before relying on it. |
| A tool, agent, or custom provider workflow is not represented in your Promptfoo configuration. | Configure that workflow in Promptfoo and test it before using the migrated eval. |

### Customize Your Workflow in Promptfoo

Once your migrated evaluation is working as expected, you can use Promptfoo to expand your test coverage, run evals in CI, and add red-team testing.

If you use Codex, see [Add evals to your AI application](/codex/use-cases/ai-app-evals) to build and maintain Promptfoo eval suites with the Promptfoo Codex plugin.

### Next Steps

- [Install Promptfoo](https://www.promptfoo.dev/docs/installation/)
- [Configure evaluations in Promptfoo](https://www.promptfoo.dev/docs/configuration/guide/)
- [Configure assertions and expected outputs](https://www.promptfoo.dev/docs/configuration/expected-outputs/)
- [Run Promptfoo in CI/CD](https://www.promptfoo.dev/docs/integrations/ci-cd/)
