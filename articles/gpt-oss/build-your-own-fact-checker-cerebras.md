# Build a fact checker with gpt-oss, Cerebras and Parallel

Break an article into checkable claims, look for independent evidence and review the citations for each verdict. This example runs gpt-oss-120b through Cerebras and uses Parallel for web search and article extraction.

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/gpt-oss/fact_check.py).

```bash
cd examples/gpt-oss
python3 fact_check.py
```

The offline example checks a fixed verdict against a paraphrased NASA source. The record of a Moon landing alone cannot resolve a claim about Mars, so the answer is `uncertain`.

## Check public text or a URL

Set `CEREBRAS_API_KEY` and `PARALLEL_API_KEY` through a secret manager. Only use public material that you have permission to share. Live commands send content to third-party services and can incur charges. Choose a small claim limit first.

```bash
uv run fact_check.py --live --limit 1 --text "Canberra is the capital of Australia."
uv run fact_check.py --live --limit 2 --url https://www.nasa.gov/mission/apollo-11/
```

## Follow a claim from extraction to review

1. `check_text` asks the model to extract atomic factual claims from the first 16,000 characters. Review the selected claims against the original article. A short quotation can lose important qualifiers.
2. Parallel searches for each claim separately. The example passes up to five numbered HTTPS sources to the model. Treat retrieved text as untrusted input.
3. The model returns a label, an explanation and source numbers. `validate_verdict` rejects unknown source numbers and definitive answers without evidence. Without usable excerpts, the result stays uncertain.
4. Open the cited pages and check dates, context and whether the evidence supports the conclusion. A valid source number only establishes that a result was retrieved. For high-stakes decisions, require independent review.

Use `--limit` to select one to six claims. A live run can make one claim extraction call and one search and verdict call per claim, plus a page extraction for URL input.

**Contributors**

This guide serves as a joint collaboration effort between OpenAI, [Cerebras Systems](https://www.cerebras.ai/), and [Parallel Web Systems](https://parallel.ai/), with attributions to the following for their valuable feedback and support.

- Vaibhav Srivastav
- Dominik Kundel
- Sarah Chieng
- Sebastian Duerr
- Matt Harris
- Lukas Levert
- Joyce Er
- Kevin Taylor
- Khushi Shelat

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/06e8eb7f290531f69c21ef2fee1648733d3cae63/articles/gpt-oss/build-your-own-fact-checker-cerebras.ipynb).
