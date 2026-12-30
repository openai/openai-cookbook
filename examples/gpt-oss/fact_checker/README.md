# Build a fact checker with gpt-oss, Cerebras and Parallel

Break an article into checkable claims, look for independent evidence and review the citations for each verdict. This example runs gpt-oss-120b through Cerebras and uses Parallel for web search and article extraction.

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, switch to the [gpt-oss directory](https://github.com/openai/openai-cookbook/tree/main/examples/gpt-oss) and run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/gpt-oss/fact_check.py).

```bash
cd examples/gpt-oss
python3 fact_check.py
```

The offline example pairs a fixed verdict with a paraphrase of NASA’s Apollo 11 page. Run this snippet from the same directory to see how the validator resolves a citation.

```python
import json

from fact_check import EXAMPLE, SAMPLE, validate_verdict

verdict = {
    "label": "uncertain",
    "reason": "The Apollo 11 record describes the Moon and alone cannot rule out other missions.",
    "sources": [1],
}
print(json.dumps(validate_verdict(SAMPLE, verdict, [EXAMPLE]), indent=2))
```

The script prints a list with this one report.

```json
{
  "claim": "Humans landed on Mars in 1969.",
  "label": "uncertain",
  "reason": "The Apollo 11 record describes the Moon and alone cannot rule out other missions.",
  "evidence": [
    {
      "url": "https://www.nasa.gov/mission/apollo-11/",
      "excerpt": "Apollo 11 landed on the Moon in July 1969."
    }
  ]
}
```

Try changing `[1]` to `[2]`. The validator raises `ValueError: Cite numbered search results only` because the example supplies just one source. Even a valid citation can leave the claim unresolved. Apollo 11’s destination tells us nothing about whether a different mission reached Mars.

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

In `check_text`, the search uses the extracted claim as the query. Here `web` is the authenticated Parallel client. The order of this list determines the source numbers the model can cite.

```python
def search_sources(web, claim):
    hits = web.search(
        search_queries=[claim],
        mode="basic",
        objective="Find authoritative primary sources that confirm or contradict this claim.",
        max_chars_total=8000,
    )
    return [
        {"url": r.url, "excerpt": " ".join(r.excerpts)[:1600]}
        for r in hits.results
        if r.excerpts and r.url.startswith("https://")
    ][:5]
```

Use `--limit` to select one to six claims. Budget for one claim extraction call, up to one search and one verdict call per claim, and a page extraction for URL input.

**Disclaimer**

This is an educational example. Treat article text and search results as untrusted input. Before accepting arbitrary URLs in a service, restrict destinations and redirects. Review the cited passages for relevance and check claims against independent sources.

**Contributors**

OpenAI, [Cerebras Systems](https://www.cerebras.ai/), and [Parallel Web Systems](https://parallel.ai/) collaborated on this guide. Thanks to the following contributors for their feedback and support.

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
