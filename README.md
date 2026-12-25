<a href="https://developers.openai.com/cookbook">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="/images/openai-cookbook-white.png">
    <img alt="OpenAI Cookbook" src="/images/openai-cookbook.png" width="400">
  </picture>
</a>

> ✨ Browse the [OpenAI Cookbook](https://developers.openai.com/cookbook)

Example code and guides for accomplishing common tasks with the [OpenAI API](https://developers.openai.com/api/docs/concepts). To run these examples, you'll need an OpenAI account and associated API key ([create a free account here](https://platform.openai.com/signup)). Set an environment variable called `OPENAI_API_KEY` with your API key. Alternatively, in most IDEs such as Visual Studio Code, you can create an `.env` file at the root of your repo containing `OPENAI_API_KEY=<your API key>`, which will be picked up by the notebooks.

Most code examples are written in Python, though the concepts can be applied in any language.

For other useful tools, guides and courses, check out these [related resources from around the web](https://developers.openai.com/cookbook/articles/related_resources).

## Run browser examples locally

To explore 13 demos and recordings without an API key, use Node.js 24 or later
with npm. Run these commands at the root of your checkout.

```sh
npm ci --ignore-scripts
npm start
```

Open the local URL Vite prints. Select a demo, then press Ctrl+C in the terminal
when you finish. Run `npm start` again to pick up edits.

For apps with a backend, follow the example's setup instructions. The
[data analyst](examples/agents_api/apps/data_analyst/README.md) and
[Deployment Manager](examples/agents_sdk/deployment_manager/README.md) start
with `uv run`. The [browser translation demo](examples/voice_solutions/realtime_translation_guide/browser-translation-demo/README.md)
uses `npm start` from its own folder. Exported HTML reports open directly in a browser.

## Archived recipes

Browse the [Cookbook archive](https://developers.openai.com/cookbook/archive) for historical examples. They may use outdated models, APIs, or dependencies.

For the original code and data, open the [repository snapshot](https://github.com/openai/openai-cookbook/tree/c57984af4a98bdca7fc46ac461f32e184ee98ad9) or find a recipe by title in its [registry](https://github.com/openai/openai-cookbook/blob/c57984af4a98bdca7fc46ac461f32e184ee98ad9/registry.yaml). To fix an old GitHub link, replace `main` in the URL with `c57984af4a98bdca7fc46ac461f32e184ee98ad9`.

## License

MIT License
