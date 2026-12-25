<a href="https://developers.openai.com/cookbook">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="/images/openai-cookbook-white.png">
    <img alt="OpenAI Cookbook" src="/images/openai-cookbook.png" width="400">
  </picture>
</a>

> ✨ Browse the [OpenAI Cookbook](https://developers.openai.com/cookbook)

The OpenAI Cookbook offers runnable examples and guides for the [OpenAI API](https://developers.openai.com/api/docs/concepts). Most examples use Python, and you can apply the concepts in other languages.

## Run a Python example

Install [uv](https://docs.astral.sh/uv/getting-started/installation/). From the repository root, preview a [customer support routing request](examples/decisions/README.md) without an API key.

```bash
uv run --no-env-file --python 3.14 examples/decisions/run_customer_request_routing.py --message "My new card is late."
```

The command prints the endpoint and JSON request body. Each example documents its own dependencies and any live steps. For live OpenAI API calls, [create an API key](https://platform.openai.com/signup) and set `OPENAI_API_KEY` in your environment. Use a local `.env` file only when the example or your development environment loads it.

See the [contributor guide](CONTRIBUTING.md#prepare-and-validate-your-change) for Python setup with uv, linting and formatting with Ruff, and type checking with ty.

For other useful tools, guides and courses, check out these [related resources from around the web](https://developers.openai.com/cookbook/articles/related_resources).

## Archived recipes

Browse the [Cookbook archive](https://developers.openai.com/cookbook/archive) for historical examples. They may use outdated models, APIs, or dependencies.

For the original code and data, open the [repository snapshot](https://github.com/openai/openai-cookbook/tree/c57984af4a98bdca7fc46ac461f32e184ee98ad9) or find a recipe by title in its [registry](https://github.com/openai/openai-cookbook/blob/c57984af4a98bdca7fc46ac461f32e184ee98ad9/registry.yaml). To fix an old GitHub link, replace `main` in the URL with `c57984af4a98bdca7fc46ac461f32e184ee98ad9`.

## License

MIT License
