# Send parallel requests within a rate budget

Use the [Python processor](../api_request_parallel_processor.py) to send a file of requests and save each result as it arrives. This example accompanies the [rate limits guide](https://developers.openai.com/api/docs/guides/rate-limits). If the job can run asynchronously and you don't need individual results right away, consider the [Batch API](https://developers.openai.com/api/docs/guides/batch).

## Check the job first

Use Python 3.11 or later and [uv](https://docs.astral.sh/uv/). Run these commands from the repository root in a POSIX shell. The scripts declare their dependencies inline. The tests simulate the API and token counter. The dry run uses the actual tokenizer, which may download its vocabulary the first time. Neither command requires an API key.

```bash
uv run --no-env-file --python 3.14 examples/parallel_requests/test_processor.py -v
uv run --no-env-file --python 3.14 examples/api_request_parallel_processor.py \
  --requests_filepath examples/data/example_requests_to_parallel_process.jsonl \
  --dry_run
```

Expect **3 requests and 22 estimated tokens**. The [input file](../data/example_requests_to_parallel_process.jsonl) has one UTF-8 JSON object per line. Each object contains the API parameters and an optional local `metadata` field. Use a unique `row_id` to match the results to the inputs. The processor keeps `metadata` out of the API request.

The dry run checks the format and token budget. It cannot verify your account limits, model access or every API parameter.

## Run three live requests

Export `OPENAI_API_KEY` with permission to create [embeddings](https://developers.openai.com/api/docs/guides/embeddings). **This command sends the three texts to OpenAI and incurs API charges.** It limits each row to one attempt. Review your inputs before running it on another file. The results contain the original requests, metadata and API responses. Keep the directory private and remove it when you finish.

```bash
output_dir=$(mktemp -d) &&
uv run --no-env-file --python 3.14 examples/api_request_parallel_processor.py \
  --requests_filepath examples/data/example_requests_to_parallel_process.jsonl \
  --save_filepath "$output_dir/results.jsonl" \
  --max_requests_per_minute 30 --max_tokens_per_minute 1000 \
  --concurrency 2 --max_attempts 1
```

Check the row IDs and vector lengths in the same terminal.

```bash
python3 - "$output_dir/results.jsonl" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as results:
    for line in results:
        request, response, metadata = json.loads(line)
        print(metadata["row_id"], len(response["data"][0]["embedding"]))
PY
```

Expect IDs 1, 2 and 3 in any order, each with a 1,536-element vector from `text-embedding-3-small`. Each line is an array containing the request and response, followed by the metadata if supplied. A failed row has a list of short errors in place of the response. The command exits with a nonzero status if a request fails.

## Adapt the processor

Use one endpoint and token encoding per file. Set `--request_url` to the full HTTPS URL. The default is `https://api.openai.com/v1/embeddings`. The processor supports these inputs.

| Endpoint | What to include |
| --- | --- |
| `/v1/embeddings` | A string, token IDs, a list of strings or a list of token ID lists in `input`. |
| `/v1/chat/completions` | Use strings for `role` and `content`. Specify a positive `max_completion_tokens` or the legacy `max_tokens`. |
| `/v1/completions` | A text or tokenized `prompt`, or a batch of prompts, for existing integrations. |

Choose `--token_encoding_name` for the model. The default `cl100k_base` fits the bundled embeddings. Chat framing costs vary by model. The estimator supports plain text and JSON mode. It excludes schema definitions, streaming, multimodal content, tools and [search models](https://developers.openai.com/api/docs/guides/tools-web-search). The processor passes optional fields through to the API. Check the model's supported parameters and omit `modalities` for ordinary text requests. The input file supplies the model. For Azure deployment paths under `/openai/deployments/`, the deployment selects the model.

The default key is for `api.openai.com` only. Use `AZURE_OPENAI_API_KEY` for Azure deployment URLs with a host ending in `.openai.azure.com` and `OPENAI_COMPATIBLE_API_KEY` for a trusted custom endpoint. Verify the destination before setting a key. The processor rejects redirects.

## Set limits and handle failures

- Keep both per-minute budgets below your project limits. Each starts full and refills continuously. Four workers share both by default. A burst can still hit a shorter service limit. Reduce `--concurrency` or lower the budgets if you see rate-limit errors.
- Each attempt spends one request and the estimated input and output tokens. Split a row that cannot fit. Use `--dry_run` before sending a large file.
- `--max_attempts` includes the initial call and defaults to five. Temporary errors use the service's retry delay when available, or exponential backoff with jitter. A 401 response, insufficient quota or a retry delay over 60 seconds on a transient HTTP error stops the job. A timeout can occur after the service accepted a request. Retries can incur additional charges.
- The processor creates a new file and refuses to append to existing results. Without `--save_filepath`, it puts `_results.jsonl` after the input filename stem. If the job stops early, check the completed rows before retrying. A request in flight can still incur charges without producing a result.

This Python utility is a [candidate](../../.github/sample-catalog.json) pending a maintainer and review date. It has no TypeScript counterpart. Repeat the offline and live checks when the API, model, tokenizer or HTTP client changes.
