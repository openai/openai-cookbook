# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "aiohttp==3.14.5",
#     "tiktoken==0.14.0",
# ]
# ///

"""Run a JSONL file of text requests under shared request and token budgets.

Start with --dry_run. See parallel_requests/README.md for a three-row example,
supported request shapes, pricing considerations and the offline test command.
"""

import argparse
import asyncio
import json
import logging
import math
import os
import random
import re
import time
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import getproxies, proxy_bypass

import aiohttp
import tiktoken

DEFAULT_URL = "https://api.openai.com/v1/embeddings"
DEFAULT_ENCODING = "cl100k_base"
MAX_RETRY_WAIT = 60
MAX_WORKERS = 64
# These 429s require account action. Waiting or resending won't help.
QUOTA_ERRORS = (
    "insufficient_quota",
    "billing_not_active",
    "credit_balance_exhausted",
    "api_key_spend_limit_exceeded",
    "project_spend_limit_exceeded",
    "organization_spend_limit_exceeded",
    "organization_usage_limit_exceeded",
)


def api_endpoint_from_url(request_url: str) -> str:
    """Use the path, never the query string, to select the estimator."""
    url = urlsplit(request_url)
    match = re.fullmatch(
        r"/(?:v1|openai/deployments/[^/]+)/(embeddings|chat/completions|completions)/?",
        url.path,
    )
    if (
        not match
        or url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.port == 0
        or not re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]+)?", url.netloc)
        or url.fragment
        or "\\" in request_url
        or any(c.isspace() or ord(c) < 32 for c in request_url)
    ):
        raise ValueError("Expected an HTTPS embeddings or text completions endpoint.")
    return match[1]


def request_headers(request_url: str, api_key: str | None) -> dict[str, str]:
    """Never send the default key to a different service or to a redirect."""
    url = urlsplit(request_url)
    azure = url.path.startswith("/openai/deployments/")
    if api_key is None:
        if url.netloc.lower() in {"api.openai.com", "api.openai.com:443"} and not azure:
            variable = "OPENAI_API_KEY"
        elif azure and re.fullmatch(
            r"[a-z0-9-]+\.openai\.azure\.com(?::443)?", url.netloc.lower()
        ):
            variable = "AZURE_OPENAI_API_KEY"
        else:
            variable = "OPENAI_COMPATIBLE_API_KEY"
        api_key = os.environ.get(variable)
        if not api_key:
            raise ValueError(f"Set {variable} for this endpoint.")
    if (
        not api_key
        or not api_key.isascii()
        or not api_key.isprintable()
        or api_key.strip() != api_key
    ):
        raise ValueError("Check the API key format.")
    return {"api-key": api_key} if azure else {"Authorization": f"Bearer {api_key}"}


def positive_int(value: int) -> int:
    if type(value) is not int or value < 1:
        raise ValueError("Expected a positive integer.")
    return value


def as_input_batch(value) -> list:
    """Treat a string or a flat list of token IDs as one input."""
    if isinstance(value, list) and value and isinstance(value[0], (str, list)):
        return value
    return [value]


def num_tokens_consumed_from_request(
    request_json: dict, api_endpoint: str, token_encoding_name: str
) -> int:
    """Estimate text tokens plus the requested output budget before dispatch."""
    encoding = tiktoken.get_encoding(token_encoding_name)

    def tokens(value):
        if isinstance(value, str):
            if api_endpoint == "embeddings" and not value:
                raise ValueError("Empty embedding input.")
            return len(encoding.encode_ordinary(value))
        if (
            isinstance(value, list)
            and value
            and all(type(i) is int and i >= 0 for i in value)
        ):
            return len(value)
        raise ValueError("Expected text or a list of token IDs.")

    if request_json.get("stream"):
        raise ValueError("Streaming responses are not supported.")
    if api_endpoint == "chat/completions":
        messages = request_json.get("messages")
        if not isinstance(messages, list) or not messages:
            raise ValueError("Expected a nonempty list of messages.")
        # Search models can run a tool even with no explicit search options.
        model = request_json.get("model", "")
        if (
            not isinstance(model, str)
            or model.startswith("gpt-5-search-api")
            or any(
                request_json.get(k) is not None
                for k in ("tools", "functions", "audio", "web_search_options")
            )
            or request_json.get("modalities") not in (None, ["text"])
            or request_json.get("response_format")
            not in (None, {"type": "text"}, {"type": "json_object"})
        ):
            raise ValueError("Only text chat messages are supported.")
        count = 2  # Approximate framing overhead, which varies by model.
        for message in messages:
            if (
                not isinstance(message, dict)
                or not {"role", "content"}
                <= message.keys()
                <= {"role", "content", "name"}
                or not all(isinstance(v, str) for v in message.values())
            ):
                raise ValueError("Expected text roles and content.")
            count += 4 + sum(tokens(v) for v in message.values())
        if "max_completion_tokens" in request_json and "max_tokens" in request_json:
            raise ValueError("Supply only one output token limit.")
        cap = request_json.get("max_completion_tokens", request_json.get("max_tokens"))
        return count + positive_int(cap) * positive_int(request_json.get("n", 1))

    if api_endpoint not in {"embeddings", "completions"}:
        raise ValueError("Unsupported API endpoint.")
    field = "input" if api_endpoint == "embeddings" else "prompt"
    batch = as_input_batch(request_json[field])
    if not all(isinstance(item, type(batch[0])) for item in batch):
        raise ValueError("Expected a homogeneous batch.")
    size = len(batch)
    count = sum(tokens(item) for item in batch)
    if api_endpoint == "embeddings":
        return count

    suffix = request_json.get("suffix")
    if suffix is not None:
        if not isinstance(suffix, str):
            raise ValueError("Expected a text suffix.")
        count += size * tokens(suffix)

    # Legacy text completions can generate best_of candidates for each prompt.
    candidates = max(
        positive_int(request_json.get("n", 1)),
        positive_int(request_json.get("best_of", 1)),
    )
    cap = request_json.get("max_tokens", 16)
    # Legacy prompt scoring can echo a prompt without generating new tokens.
    if request_json.get("echo") is True and type(cap) is int and cap == 0:
        return count
    return count + size * candidates * positive_int(cap)


class Budget:
    """One pair of token buckets shared by every worker and retry."""

    def __init__(self, rpm: float, tpm: float):
        if not all(math.isfinite(v) and v >= 1 for v in (rpm, tpm)):
            raise ValueError("Rate limits must be finite and at least 1.")
        self.rpm, self.tpm = rpm, tpm
        self.requests, self.tokens = rpm, tpm
        self.updated = self.resume_at = time.monotonic()
        self.lock = asyncio.Lock()
        self.stop_reason = None

    def stop(self, reason: str):
        # Other ready workers may run before TaskGroup cancels them.
        self.stop_reason = reason
        raise ValueError(reason)

    def defer(self, delay: float):
        if delay > MAX_RETRY_WAIT:
            self.stop("Server requested a wait over 60 seconds. Defer remaining work.")
        self.resume_at = max(self.resume_at, time.monotonic() + delay)

    async def acquire(self, cost: int):
        if cost > self.tpm:
            raise ValueError("One request exceeds the token budget.")
        async with self.lock:
            while True:
                if self.stop_reason:
                    raise ValueError(self.stop_reason)
                now = time.monotonic()
                minutes = (now - self.updated) / 60
                self.updated = now
                self.requests = min(self.rpm, self.requests + minutes * self.rpm)
                self.tokens = min(self.tpm, self.tokens + minutes * self.tpm)
                wait = max(
                    self.resume_at - now,
                    (1 - self.requests) * 60 / self.rpm,
                    (cost - self.tokens) * 60 / self.tpm,
                )
                if wait <= 0:
                    self.requests -= 1
                    self.tokens -= cost
                    return
                # Recheck the shared cooldown if another request failed during sleep.
                await asyncio.sleep(max(wait, 0.001))


def retry_delay(headers, attempt: int) -> float:
    """Prefer server guidance to exponential backoff with jitter."""
    for name, scale in [("retry-after-ms", 1000), ("Retry-After", 1)]:
        raw = headers.get(name)
        if not raw:
            continue
        try:
            delay = float(raw) / scale
        except ValueError:
            if name != "Retry-After":
                continue
            try:
                delay = parsedate_to_datetime(raw).timestamp() - time.time()
            except (ValueError, OverflowError, OSError, TypeError):
                continue
        if math.isfinite(delay) and delay > 0:
            return delay
    return random.uniform(0.5, 1) * 2 ** min(attempt, 5)  # noqa: S311 - retry jitter


def decode_success_response(raw: str):
    """Reject numbers that cannot be written to the strict JSONL results."""

    def finite_float(value: str) -> float:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Non-finite response number.")
        return number

    return json.loads(raw, parse_float=finite_float, parse_constant=finite_float)


def is_expected_response(endpoint: str, body: dict, data: object) -> bool:
    if not isinstance(data, dict) or "error" in data:
        return False
    items = data.get("data" if endpoint == "embeddings" else "choices")
    if not isinstance(items, list) or not items:
        return False
    if endpoint == "embeddings":
        expected_count = len(as_input_batch(body["input"]))
    else:
        expected_count = body.get("n", 1)
        if endpoint == "completions":
            # The API returns n choices per prompt even when best_of is larger.
            expected_count *= len(as_input_batch(body["prompt"]))
    if len(items) != expected_count:
        return False
    return all(isinstance(item, dict) for item in items)


async def send(session, url, body, cost, budget, attempts, api_headers):
    """Return a response object or sanitized errors in the original JSONL format."""
    errors = []
    for attempt in range(attempts):
        await budget.acquire(cost)
        status = data = None
        try:
            async with session.post(
                url, json=body, headers=api_headers, allow_redirects=False
            ) as response:
                status = response.status
                headers = response.headers
                if status == 401:
                    budget.stop("HTTP 401. Check your credentials before resuming.")
                # A service delay applies to the whole file, even if this row
                # cannot be retried or its response body is incomplete.
                transient = status in (408, 409, 429) or 500 <= status < 600
                if transient:
                    budget.defer(retry_delay(headers, attempt))
                # Keep error bodies readable so a quota code can still stop retries.
                loads = decode_success_response if 200 <= status < 300 else json.loads
                try:
                    data = await response.json(content_type=None, loads=loads)
                except ValueError:
                    data = None
        except (aiohttp.ClientError, TimeoutError):
            # If headers already arrived, preserve the service's status and
            # retry instructions. Don't replay a 2xx with an unreadable body.
            if status is None:
                errors.append("Connection failed or timed out.")
                if attempt + 1 < attempts:
                    await asyncio.sleep(retry_delay({}, attempt))
                continue

        if 200 <= status < 300:
            if is_expected_response(api_endpoint_from_url(url), body, data):
                return data
            return [*errors, "Unexpected response."]

        error = data.get("error") if isinstance(data, dict) else None
        quota = isinstance(error, dict) and (
            error.get("code") in QUOTA_ERRORS
            or error.get("type") == "insufficient_quota"
        )
        if status == 429 and quota:
            budget.stop("HTTP 429. Check available quota before resuming.")
        errors.append(f"HTTP {status}")
        if not transient or headers.get("x-should-retry", "").lower() == "false":
            break
    return errors


def read_requests(source, endpoint, encoding, token_limit, *, require_model):
    """Read one UTF-8 record at a time. Metadata belongs only in the results."""
    for line, raw in enumerate(source, 1):
        try:
            body = json.loads(raw.decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError
            if require_model and (
                not isinstance(body.get("model"), str) or not body["model"].strip()
            ):
                raise ValueError
            json.dumps(body, allow_nan=False)
            metadata = [body.pop("metadata")] if "metadata" in body else []
            cost = num_tokens_consumed_from_request(body, endpoint, encoding)
        except (ValueError, TypeError, KeyError, RecursionError):
            raise ValueError(
                f"Invalid or unsupported request at line {line}."
            ) from None
        if cost > token_limit:
            raise ValueError(
                f"Line {line} needs {cost} tokens, above the per-minute budget. "
                "Split the input or check your limit."
            )
        yield line, body, metadata, cost


async def process_api_requests_from_file(
    requests_filepath: str,
    save_filepath: str,
    request_url: str,
    api_key: str | None,
    max_requests_per_minute: float,
    max_tokens_per_minute: float,
    token_encoding_name: str,
    max_attempts: int,
    logging_level: int,
    *,
    concurrency: int = 4,
    dry_run: bool = False,
) -> int:
    """Process records in parallel. Return the number of failed requests."""
    logging.basicConfig(level=logging_level)
    endpoint = api_endpoint_from_url(request_url)
    budget = Budget(max_requests_per_minute, max_tokens_per_minute)
    positive_int(max_attempts)
    if positive_int(concurrency) > MAX_WORKERS:
        raise ValueError(f"Use at most {MAX_WORKERS} workers.")
    tiktoken.get_encoding(token_encoding_name)
    completed = failed = 0

    async def worker():
        nonlocal completed, failed
        # Taking one record and writing one result are synchronous. Only the
        # network requests and budget waits yield to other workers.
        try:
            for line, body, metadata, cost in jobs:
                result = await send(
                    session, request_url, body, cost, budget, max_attempts, headers
                )
                if budget.stop_reason:
                    return
                output.write(
                    json.dumps([body, result, *metadata], allow_nan=False) + "\n"
                )
                output.flush()
                completed += 1
                if isinstance(result, list):
                    logging.error("Line %s failed (%s).", line, result[-1])
                    failed += 1
        except Exception:
            # Signal peers before TaskGroup schedules cancellation. A failed
            # save must prevent further sends and writes to the damaged file.
            budget.stop_reason = budget.stop_reason or "Another worker failed."
            raise

    with open(requests_filepath, "rb") as source:
        jobs = read_requests(
            source,
            endpoint,
            token_encoding_name,
            budget.tpm,
            require_model=urlsplit(request_url).path.startswith("/v1/"),
        )
        if dry_run:
            total = count = 0
            for _, _, _, tokens in jobs:
                count += 1
                total += tokens
            print(f"{count} requests, {total} estimated tokens. No API calls.")
            return 0

        headers = request_headers(request_url, api_key)
        # Honor HTTPS proxies without letting aiohttp load API credentials from .netrc.
        proxy = getproxies().get("https")
        if proxy and proxy_bypass(urlsplit(request_url).netloc):
            proxy = None
        # Session defaults can also reach CONNECT. Only attach keys to the API POST.
        async with aiohttp.ClientSession(proxy=proxy) as session:
            # Exclusive creation protects the input, aliases and previous runs.
            with open(
                save_filepath,
                "x",
                encoding="utf-8",
                opener=lambda path, flags: os.open(path, flags, 0o600),
            ) as output:
                try:
                    async with asyncio.TaskGroup() as group:
                        for _ in range(concurrency):
                            group.create_task(worker())
                except ExceptionGroup as group_errors:
                    # All workers are now stopped. Preserve the first cause.
                    raise group_errors.exceptions[0] from None
    logging.info("Completed %d requests, %d failed.", completed, failed)
    return failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests_filepath", required=True, type=Path)
    parser.add_argument("--save_filepath", type=Path)
    parser.add_argument("--request_url", default=DEFAULT_URL)
    parser.add_argument("--api_key", help=argparse.SUPPRESS)  # Legacy CLI option.
    parser.add_argument("--max_requests_per_minute", type=float, default=1500)
    parser.add_argument("--max_tokens_per_minute", type=float, default=125000)
    parser.add_argument("--token_encoding_name", default=DEFAULT_ENCODING)
    parser.add_argument("--max_attempts", type=int, default=5)
    parser.add_argument("--logging_level", type=int, default=logging.INFO)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument(
        "--dry_run",
        action="store_true",
        help="Check the input without API calls or an output file.",
    )
    args = parser.parse_args()
    try:
        if args.save_filepath is None:
            path = args.requests_filepath
            args.save_filepath = path.with_name(f"{path.stem}_results.jsonl")
        failures = asyncio.run(process_api_requests_from_file(**vars(args)))
    except FileExistsError:
        parser.error("Result file already exists. Choose a new --save_filepath.")
    except OSError:
        parser.error(
            "Could not read input or save results. Check files and permissions."
        )
    except ValueError as error:
        parser.error(str(error))
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
