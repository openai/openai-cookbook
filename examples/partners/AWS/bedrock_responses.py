"""Exercise the Responses API on Amazon Bedrock using a synthetic order."""

import argparse
import base64
import json
import os
import re
import shlex
import textwrap
import time
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import pandas as pd
import requests
from openai import OpenAI

DEFAULT_REGION = "us-west-2"
DEFAULT_MODEL = "openai.gpt-5.4"
PREFERRED_MODELS = [DEFAULT_MODEL]


def gpt_version_tuple(model_id: str) -> tuple[int, int] | None:
    normalized = model_id.lower().removeprefix("openai.")
    if not normalized.startswith("gpt-"):
        return None
    version = normalized.removeprefix("gpt-").split("-")[0]
    parts = version.split(".")
    try:
        major = int(parts[0])
        minor = int(parts[1]) if len(parts) > 1 else 0
    except ValueError:
        return None
    return major, minor


def prompt_cache_retention_for_model(model_id: str) -> str:
    version = gpt_version_tuple(model_id)
    if version and version >= (5, 5):
        return "24h"
    return "in_memory"


def display_wrapped_table(df, *, max_col_width_px=520, index=False):
    print(df.to_string(index=index) if not df.empty else "(no rows)")


def env_value(*names: str) -> str | None:
    for name in names:
        value = os.environ.get(name)
        if value:
            return value
    return None


def env_flag(name: str, default: bool = False) -> bool:
    value = env_value(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def normalize_base_url(url: str) -> str:
    url = url.strip().rstrip("/")
    if url.endswith("/responses"):
        return url[: -len("/responses")]
    return url


def responses_url(base_url: str) -> str:
    return f"{normalize_base_url(base_url)}/responses"


API_TIMEOUT_SECONDS = float(env_value("BEDROCK_REQUEST_TIMEOUT_SECONDS") or "60")
MAX_RETRIES = int(env_value("BEDROCK_MAX_RETRIES") or "0")
CLEAN_UP_STORED_RESPONSES = env_flag("BEDROCK_CLEANUP_STORED_RESPONSES", True)
FAIL_ON_CHECK_FAILURE = env_flag("BEDROCK_FAIL_ON_CHECK_FAILURE", False)
RUN_RESPONSIVENESS_CHECK = env_flag("BEDROCK_RESPONSIVENESS_CHECK", True)
TRANSIENT_STATUS_CODES = {408, 409, 429, 500, 502, 503, 504}


def list_openai_models(client: OpenAI) -> list[str]:
    return sorted(
        model.id for model in client.models.list(timeout=API_TIMEOUT_SECONDS).data
    )


def resolve_model_id(client: OpenAI | None) -> tuple[str, list[str], str | None]:
    configured_model = env_value("BEDROCK_MODEL")
    available_models: list[str] = []
    model_discovery_note: str | None = None

    if client is not None:
        try:
            available_models = list_openai_models(client)
        except Exception as exc:
            status_code = getattr(exc, "status_code", None)
            if status_code == 404:
                model_discovery_note = "This endpoint did not expose model-list metadata. The guide will continue with the configured model."
            else:
                model_discovery_note = (
                    "Model discovery failed. Continuing with the configured model. "
                    + error_text(exc)[:240]
                )

    if configured_model:
        return configured_model, available_models, model_discovery_note

    for candidate in PREFERRED_MODELS:
        if candidate in available_models:
            return candidate, available_models, model_discovery_note

    for candidate in available_models:
        if candidate.startswith("openai."):
            return candidate, available_models, model_discovery_note

    if available_models:
        return available_models[0], available_models, model_discovery_note

    return PREFERRED_MODELS[0], available_models, model_discovery_note


RESULTS_SUMMARY: list[dict[str, Any]] = []
EXAMPLE_RESPONSES: list[dict[str, str]] = []
STORED_RESPONSE_IDS: list[str] = []
OUTPUT_WIDTH = 100
MAX_DISPLAY_TEXT_CHARS = int(env_value("BEDROCK_MAX_DISPLAY_CHARS") or "1200")


def truncate_display_text(text: Any, *, limit: int = MAX_DISPLAY_TEXT_CHARS) -> str:
    rendered = str(text).strip()
    if len(rendered) <= limit:
        return rendered
    return (
        rendered[:limit].rstrip()
        + "\n[Display truncated for readability. Inspect the Python variable for the full value.]"
    )


def compact_text(text: Any, limit: int = 220) -> str:
    rendered = " ".join(str(text).split())
    if len(rendered) <= limit:
        return rendered
    return rendered[:limit].rstrip() + "..."


def require(condition: Any, message: str) -> None:
    if not condition:
        raise ValueError(message)


def warn_or_raise(condition: bool, message: str) -> bool:
    if condition:
        return True
    print("Warning:", message)
    if FAIL_ON_CHECK_FAILURE:
        raise AssertionError(message)
    return False


def display_text_block(label, text, *, limit=MAX_DISPLAY_TEXT_CHARS):
    print(label, truncate_display_text(text, limit=limit))


def print_wrapped(text: Any, *, width: int = OUTPUT_WIDTH) -> None:
    print(
        textwrap.fill(
            str(text),
            width=width,
            break_long_words=True,
            break_on_hyphens=False,
        )
    )


def print_json(value: Any, *, width: int = OUTPUT_WIDTH) -> None:
    display_json_block("JSON", value)


def print_label(label: str) -> None:
    print(label)


def print_labeled_text(label: str, text: Any) -> None:
    display_text_block(label, text)


def print_labeled_json(label: str, value: Any) -> None:
    display_json_block(label, value)


def display_json_block(
    label: str, value: Any, *, limit: int = MAX_DISPLAY_TEXT_CHARS
) -> None:
    rendered = json.dumps(value, indent=2, default=str)
    display_text_block(label, rendered, limit=limit)


def summarize_content(content: Any) -> str:
    if isinstance(content, str):
        return compact_text(content)
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if not isinstance(item, dict):
                parts.append(compact_text(item, 80))
                continue
            item_type = item.get("type", "item")
            if item_type == "input_text":
                parts.append(f"input_text: {compact_text(item.get('text', ''), 120)}")
            elif item_type == "input_file":
                parts.append(f"input_file: {item.get('filename', '<inline file>')}")
            else:
                parts.append(item_type)
        return "; ".join(parts)
    return compact_text(content)


def summarize_input(input_value: Any) -> str:
    if isinstance(input_value, str):
        return compact_text(input_value, 260)
    if isinstance(input_value, list):
        messages: list[str] = []
        for item in input_value[:4]:
            if isinstance(item, dict):
                role = item.get("role", item.get("type", "item"))
                messages.append(
                    f"{role}: {summarize_content(item.get('content', item))}"
                )
            else:
                messages.append(compact_text(item, 120))
        suffix = f"; +{len(input_value) - 4} more" if len(input_value) > 4 else ""
        return f"{len(input_value)} item(s): " + "; ".join(messages) + suffix
    return compact_text(input_value, 260)


def summarize_text_format(text_config: Any) -> str:
    if not isinstance(text_config, dict):
        return compact_text(text_config)
    fmt = text_config.get("format")
    if isinstance(fmt, dict):
        fmt_type = fmt.get("type")
        if fmt_type == "json_schema":
            schema = fmt.get("schema") or {}
            required = schema.get("required") or []
            return f"json_schema: {fmt.get('name')} strict={fmt.get('strict')} required={len(required)} fields"
        if fmt_type:
            return str(fmt_type)
    return compact_text(text_config)


def request_summary_rows(payload: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    ordered_keys = [
        "model",
        "max_output_tokens",
        "store",
        "background",
        "service_tier",
        "previous_response_id",
        "parallel_tool_calls",
        "prompt_cache_key",
        "prompt_cache_retention",
    ]
    for key in ordered_keys:
        if key in payload:
            rows.append({"field": key, "value": compact_text(payload[key], 180)})
    if "reasoning" in payload:
        rows.append(
            {"field": "reasoning", "value": compact_text(payload["reasoning"], 180)}
        )
    if "text" in payload:
        rows.append(
            {"field": "text format", "value": summarize_text_format(payload["text"])}
        )
    if "include" in payload:
        rows.append(
            {"field": "include", "value": compact_text(payload["include"], 180)}
        )
    if "tools" in payload:
        tool_names = [
            tool.get("name", tool.get("type", "tool"))
            for tool in payload.get("tools", [])
        ]
        rows.append({"field": "tools", "value": ", ".join(tool_names)})
    if "tool_choice" in payload:
        rows.append(
            {"field": "tool_choice", "value": compact_text(payload["tool_choice"], 180)}
        )
    if "input" in payload:
        rows.append({"field": "input", "value": summarize_input(payload["input"])})
    return rows


def print_request_shape(payload: dict[str, Any]) -> None:
    rows = request_summary_rows(redact_payload(payload))
    print_label("Request shape")
    display_wrapped_table(pd.DataFrame(rows), max_col_width_px=520)


def print_response_summary(response_or_summary: Any) -> None:
    summary = (
        response_or_summary
        if isinstance(response_or_summary, dict) and "output" not in response_or_summary
        else summarize_response(response_or_summary)
    )
    preferred = [
        "id",
        "model",
        "status",
        "output_item_types",
        "input_tokens",
        "cached_input_tokens",
        "output_tokens",
        "total_tokens",
        "reasoning_output_tokens",
        "service_tier",
    ]
    rows = [
        {"field": key, "value": compact_text(summary.get(key), 220)}
        for key in preferred
        if key in summary
    ]
    print_label("Response summary")
    display_wrapped_table(pd.DataFrame(rows), max_col_width_px=420)


def print_key_takeaway(text: str) -> None:
    print("Key takeaway:", text)


def redact_payload(payload: dict[str, Any]) -> dict[str, Any]:
    def redact(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: (
                    "<inline file data redacted for display>"
                    if key == "file_data"
                    else redact(item)
                )
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [redact(item) for item in value]
        return value

    return json.loads(json.dumps(redact(payload), default=str))


def compact_detail(detail: Any) -> str:
    if isinstance(detail, (dict, list)):
        return compact_text(json.dumps(detail, default=str), 500)
    return compact_text(detail, 500)


def record_check(name: str, status: str, detail: Any = "") -> None:
    RESULTS_SUMMARY.append(
        {"name": name, "status": status, "detail": compact_detail(detail)}
    )


def record_response(
    example: str, response_type: str, content: Any, limit: int = 900
) -> None:
    if isinstance(content, pd.DataFrame):
        rendered = content.to_json(orient="records", indent=2)
    elif isinstance(content, (dict, list)):
        rendered = json.dumps(content, indent=2, default=str)
    else:
        rendered = str(content)
    rendered = rendered.strip()
    if len(rendered) > limit:
        rendered = rendered[:limit].rstrip() + chr(10) + "..."
    EXAMPLE_RESPONSES.append(
        {
            "example": example,
            "response_type": response_type,
            "response": rendered,
        }
    )


def print_response_gallery() -> pd.DataFrame:
    gallery = pd.DataFrame(EXAMPLE_RESPONSES)
    if gallery.empty:
        gallery = pd.DataFrame(columns=["example", "response_type", "response"])
    display_wrapped_table(gallery, max_col_width_px=620)
    return gallery


def normalize_error(response: requests.Response, body: Any) -> dict[str, Any]:
    return {
        "exception_class": "HTTPError",
        "status_code": response.status_code,
        "retryable": response.status_code in TRANSIENT_STATUS_CODES,
        "request_id": response.headers.get("x-request-id"),
        "body": body,
    }


def error_text(exc: Exception) -> str:
    token = env_value("AWS_BEARER_TOKEN_BEDROCK")
    return str(exc).replace(token, "[redacted]") if token else str(exc)


def describe_api_error(exc: Exception) -> dict[str, Any]:
    try:
        parsed = json.loads(error_text(exc))
        if isinstance(parsed, dict) and "status_code" in parsed:
            return {
                "exception_class": type(exc).__name__,
                "status_code": parsed.get("status_code"),
                "retryable": parsed.get("retryable"),
                "request_id": parsed.get("request_id"),
                "message": compact_text(parsed.get("body", parsed), 500),
            }
    except Exception:
        pass

    status_code = getattr(exc, "status_code", None)
    response = getattr(exc, "response", None)
    request_id = None
    if response is not None:
        headers = getattr(response, "headers", {})
        request_id = headers.get("x-request-id") if hasattr(headers, "get") else None
    return {
        "exception_class": type(exc).__name__,
        "status_code": status_code,
        "retryable": status_code in TRANSIENT_STATUS_CODES,
        "request_id": request_id,
        "message": error_text(exc)[:500],
    }


def to_dict(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [to_dict(item) for item in value]
    if isinstance(value, dict):
        return {key: to_dict(item) for key, item in value.items()}
    return value


def output_text(response: Any) -> str:
    direct = getattr(response, "output_text", None)
    if direct:
        return direct
    data = to_dict(response)
    pieces: list[str] = []
    for item in data.get("output", []) or []:
        for content in item.get("content", []) or []:
            if content.get("type") == "output_text":
                pieces.append(content.get("text", ""))
    return "".join(pieces)


def response_items(response: Any) -> list[dict[str, Any]]:
    data = to_dict(response)
    return list(data.get("output", []) or [])


def first_output_item(response: Any, item_type: str) -> dict[str, Any] | None:
    for item in response_items(response):
        if item.get("type") == item_type:
            return item
    return None


def summarize_response(response: Any) -> dict[str, Any]:
    data = to_dict(response)
    usage = data.get("usage") or {}
    input_details = usage.get("input_tokens_details") or {}
    output_details = usage.get("output_tokens_details") or {}
    return {
        "id": data.get("id"),
        "model": data.get("model"),
        "status": data.get("status"),
        "output_item_types": [
            item.get("type") for item in data.get("output", []) or []
        ],
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "total_tokens": usage.get("total_tokens"),
        "cached_input_tokens": input_details.get("cached_tokens"),
        "reasoning_output_tokens": output_details.get("reasoning_tokens"),
        "service_tier": data.get("service_tier"),
    }


def validate_support_triage(payload: dict[str, Any]) -> dict[str, Any]:
    require("ticket_id" in payload, "Missing key: ticket_id")
    require(
        payload.get("ticket_id") == "TICKET-7429",
        "Ticket ID did not match expected value.",
    )
    require("required_actions" in payload, "Missing key: required_actions")
    require(
        isinstance(payload.get("required_actions"), list),
        "required_actions must be a list.",
    )
    require(
        len(payload["required_actions"]) >= 2,
        "required_actions should contain at least two actions.",
    )
    return payload


def get_order_status(order_id: str) -> dict[str, Any]:
    orders = {
        "ORDER-8831": {
            "order_id": "ORDER-8831",
            "customer_id": "CUST-1042",
            "item": "standing desk replacement",
            "status": "delayed",
            "carrier_scan": "No movement for 36 hours at Denver sort center",
            "promised_delivery": (date.today() + timedelta(days=2)).isoformat(),
            "recommended_policy": "If delay exceeds 48 hours, offer expedited replacement or 15% concession with agent approval.",
        },
        "ORDER-2044": {
            "order_id": "ORDER-2044",
            "customer_id": "CUST-1042",
            "item": "ergonomic chair",
            "status": "delivered",
            "carrier_scan": "Delivered yesterday at front desk",
            "promised_delivery": (date.today() - timedelta(days=1)).isoformat(),
            "recommended_policy": "Confirm delivery details before opening a replacement request.",
        },
    }
    return orders.get(
        order_id, {"order_id": order_id, "status": "unknown", "customer_id": None}
    )


def get_customer_profile(customer_id: str) -> dict[str, Any]:
    profiles = {
        "CUST-1042": {
            "customer_id": "CUST-1042",
            "name": "Maya Chen",
            "loyalty_tier": "Gold",
            "region": "California",
            "recent_issue": "Damaged standing desk replacement",
            "contact_preference": "email with SMS updates for shipping changes",
        }
    }
    return profiles.get(
        customer_id, {"customer_id": customer_id, "loyalty_tier": "unknown"}
    )


def dispatch_tool_call(call: dict[str, Any]) -> dict[str, Any]:
    name = call["name"]
    args = json.loads(call["arguments"])
    if name == "get_order_status":
        output = get_order_status(**args)
    elif name == "get_customer_profile":
        output = get_customer_profile(**args)
    else:
        raise ValueError(f"Unsupported tool: {name}")
    return {
        "type": "function_call_output",
        "call_id": call["call_id"],
        "output": json.dumps(output),
    }


def make_simple_pdf(lines: list[str]) -> bytes:
    def pdf_escape(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    stream_lines = ["BT", "/F1 11 Tf", "72 740 Td", "15 TL"]
    for idx, line in enumerate(lines):
        if idx:
            stream_lines.append("T*")
        stream_lines.append(f"({pdf_escape(line)}) Tj")
    stream_lines.append("ET")
    stream = "\n".join(stream_lines).encode("latin-1", "replace")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length "
        + str(len(stream)).encode("ascii")
        + b" >>\nstream\n"
        + stream
        + b"\nendstream",
    ]

    pdf = b"%PDF-1.4\n"
    offsets = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += f"{idx} 0 obj\n".encode("ascii") + obj + b"\nendobj\n"
    xref_offset = len(pdf)
    pdf += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii")
    for offset in offsets[1:]:
        pdf += f"{offset:010d} 00000 n \n".encode("ascii")
    pdf += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode(
        "ascii"
    )
    return pdf


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help="Run the paid Bedrock feature tour, including stored responses.",
    )
    args = parser.parse_args()
    if not args.live:
        order = dispatch_tool_call(
            {
                "name": "get_order_status",
                "arguments": json.dumps({"order_id": "ORDER-8831"}),
                "call_id": "demo",
            }
        )
        print(json.dumps(order, indent=2))
        print("Local PDF size:", len(make_simple_pdf(["BrightCart", "ORDER-8831"])))
        return
    run_live()


def run_live():
    RESULTS_SUMMARY.clear()
    EXAMPLE_RESPONSES.clear()
    STORED_RESPONSE_IDS.clear()
    AWS_REGION = (env_value("AWS_REGION") or DEFAULT_REGION).strip() or DEFAULT_REGION
    BEDROCK_MODEL = (
        env_value("BEDROCK_MODEL") or DEFAULT_MODEL
    ).strip() or DEFAULT_MODEL

    if not re.fullmatch(r"[a-z]{2}(?:-[a-z]+)+-[0-9]+", AWS_REGION):
        raise ValueError("Invalid AWS region")
    BEDROCK_BASE_URL = f"https://bedrock-mantle.{AWS_REGION}.api.aws/openai/v1"
    if (
        env_value("BEDROCK_BASE_URL")
        and normalize_base_url(env_value("BEDROCK_BASE_URL")) != BEDROCK_BASE_URL
    ):
        raise ValueError("Use the regional Bedrock Mantle endpoint for AWS_REGION.")
    RESPONSES_URL = responses_url(BEDROCK_BASE_URL)
    AWS_BEARER_TOKEN_BEDROCK = env_value("AWS_BEARER_TOKEN_BEDROCK")

    if not AWS_BEARER_TOKEN_BEDROCK:
        raise RuntimeError(
            "AWS_BEARER_TOKEN_BEDROCK is required to run the live examples."
        )

    http = requests.Session()
    http.headers.update(
        {
            "Authorization": f"Bearer {AWS_BEARER_TOKEN_BEDROCK}",
            "Content-Type": "application/json",
        }
    )

    client = OpenAI(
        api_key=AWS_BEARER_TOKEN_BEDROCK,
        base_url=BEDROCK_BASE_URL,
        max_retries=0,
        timeout=API_TIMEOUT_SECONDS,
    )
    BASE_URL = BEDROCK_BASE_URL

    config_rows = [
        {"setting": "AWS_REGION", "value": AWS_REGION},
        {"setting": "BEDROCK_MODEL", "value": BEDROCK_MODEL},
        {"setting": "BEDROCK_BASE_URL", "value": BEDROCK_BASE_URL},
        {
            "setting": "SDK client",
            "value": "OpenAI(api_key=AWS_BEARER_TOKEN_BEDROCK, base_url=BEDROCK_BASE_URL)",
        },
        {"setting": "cleanup stored responses", "value": CLEAN_UP_STORED_RESPONSES},
    ]
    display_wrapped_table(pd.DataFrame(config_rows), max_col_width_px=680)

    EXPLICIT_MODEL = env_value("BEDROCK_MODEL")
    MODEL_ID, AVAILABLE_MODELS, MODEL_DISCOVERY_NOTE = resolve_model_id(client)
    PROMPT_CACHE_RETENTION = prompt_cache_retention_for_model(MODEL_ID)
    PROMPT_CACHE_RETENTION_NOTE = "GPT-5.5 and later use 24h extended prompt caching; earlier GPT-5 models can use in_memory."

    config_rows = [
        {
            "selected_model": MODEL_ID,
            "model_was_explicit": bool(EXPLICIT_MODEL),
            "model_catalog_status": "listed"
            if AVAILABLE_MODELS
            else "using configured model",
            "discovered_model_count": len(AVAILABLE_MODELS),
            "prompt_cache_retention": PROMPT_CACHE_RETENTION,
            "prompt_cache_retention_note": PROMPT_CACHE_RETENTION_NOTE,
            "note": MODEL_DISCOVERY_NOTE or "Model selection is ready.",
        }
    ]
    display_wrapped_table(pd.DataFrame(config_rows), max_col_width_px=620)

    if AVAILABLE_MODELS:
        display_wrapped_table(
            pd.DataFrame({"available_models": AVAILABLE_MODELS[:25]}),
            max_col_width_px=520,
        )
    else:
        print("Continuing with:", MODEL_ID)

    def endpoint(path: str) -> str:
        return f"{BEDROCK_BASE_URL}/{path.lstrip('/')}"

    def request_json(
        method: str, path: str, *, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        response = http.request(
            method,
            endpoint(path),
            json=payload,
            timeout=API_TIMEOUT_SECONDS,
            allow_redirects=False,
        )
        try:
            body = response.json() if response.text else {}
        except json.JSONDecodeError:
            body = {"raw_text": response.text}
        if response.status_code >= 400:
            raise RuntimeError(
                json.dumps(normalize_error(response, body), indent=2, default=str)
            )
        return body

    def call_with_retries(
        label: str, func: Callable[..., Any], *args: Any, **kwargs: Any
    ) -> Any:
        kwargs.setdefault("timeout", API_TIMEOUT_SECONDS)
        last_exc: Exception | None = None
        for attempt in range(1, MAX_RETRIES + 2):
            try:
                return func(*args, **kwargs)
            except Exception as exc:
                last_exc = exc
                error = describe_api_error(exc)
                should_retry = bool(error["retryable"] and attempt <= MAX_RETRIES)
                if not should_retry:
                    raise
                time.sleep(min(2 ** (attempt - 1), 8))
        raise RuntimeError(f"{label} failed after retries") from last_exc

    def create_response(**kwargs: Any) -> Any:
        kwargs.setdefault("model", MODEL_ID)
        return call_with_retries("responses.create", client.responses.create, **kwargs)

    def retrieve_response(response_id: str) -> Any:
        return call_with_retries(
            "responses.retrieve", client.responses.retrieve, response_id
        )

    def delete_response(response_id: str) -> Any:
        return call_with_retries(
            "responses.delete", client.responses.delete, response_id
        )

    def remember_stored_response(response: Any) -> None:
        response_id = getattr(response, "id", None) or to_dict(response).get("id")
        if response_id:
            STORED_RESPONSE_IDS.append(response_id)

    def handle_example_error(features: str | list[str], exc: Exception) -> None:
        feature_list = [features] if isinstance(features, str) else features
        error = describe_api_error(exc)
        for feature in feature_list:
            record_check(feature, "warn", error)
        print_labeled_text(
            "Result", "This live call did not complete in this environment."
        )
        print_labeled_json("Response summary", error)

    def build_curl_command(payload: dict[str, Any]) -> str:
        body = json.dumps(payload)
        return " ".join(
            [
                "curl",
                "-sS",
                shlex.quote(RESPONSES_URL),
                "-H",
                shlex.quote("Content-Type: application/json"),
                "-H",
                '"Authorization: Bearer $AWS_BEARER_TOKEN_BEDROCK"',
                "-d",
                shlex.quote(body),
            ]
        )

    def run_raw_http_request(payload: dict[str, Any]) -> dict[str, Any]:
        return request_json("POST", "/responses", payload=payload)

    print("Helpers ready.")

    def preflight():
        preflight_payload = {
            "model": MODEL_ID,
            "input": "Reply with exactly: ok",
            "max_output_tokens": 1024,
            "store": False,
        }

        print_request_shape(preflight_payload)
        try:
            preflight_response = create_response(**preflight_payload)
            require(
                output_text(preflight_response).strip(),
                "Preflight response did not return output text.",
            )
            record_check("Endpoint shape", "pass", RESPONSES_URL)
            model_selection_detail = (
                f"{len(AVAILABLE_MODELS)} models discovered"
                if AVAILABLE_MODELS
                else "Using configured model; model-list metadata is not required for requests."
            )
            record_check("Model selection", "pass", model_selection_detail)
            preflight_text = output_text(preflight_response).strip()
            record_response("Endpoint verification", "text", preflight_text)
            print_labeled_text("Result", preflight_text)
            print_response_summary(preflight_response)
            print_key_takeaway(
                "A tiny response confirms that the endpoint, key, model, and request shape are working."
            )
        except Exception as exc:
            handle_example_error(["Endpoint shape", "Model selection"], exc)
            raise SystemExit("Bedrock preflight failed.") from None

    def text_and_lifecycle():
        error_taxonomy_example = {
            "normalized_fields": [
                "exception_class",
                "status_code",
                "retryable",
                "request_id",
                "message",
            ],
            "retryable_status_codes": sorted(TRANSIENT_STATUS_CODES),
            "notes": "call_with_retries(...) uses this taxonomy for transient retry handling.",
        }
        record_check("Error handling", "pass", error_taxonomy_example)
        print_json(error_taxonomy_example)

        basic_curl_payload = {
            "model": MODEL_ID,
            "input": "BrightCart customer Maya asks why replacement order ORDER-8831 is delayed. Write two labeled plain-text lines for the support agent. Do not use leading hyphens or bold text.",
            "max_output_tokens": 1024,
            "store": False,
        }

        print_request_shape(basic_curl_payload)
        print_labeled_text("Result", build_curl_command(basic_curl_payload))
        print_key_takeaway(
            "The curl command shows the raw HTTPS shape behind the SDK call."
        )

        print_request_shape(basic_curl_payload)
        try:
            basic_http_response = run_raw_http_request(basic_curl_payload)
            record_check("Text generation", "pass", basic_http_response.get("id"))
            response_text_parts = []
            for item in basic_http_response.get("output", []):
                for content in item.get("content", []):
                    if content.get("type") == "output_text":
                        response_text_parts.append(content.get("text", ""))
            raw_http_output = "".join(response_text_parts).strip()
            record_response("First raw HTTPS request", "text", raw_http_output)
            print_labeled_text("Result", raw_http_output)
            print_labeled_json(
                "Response summary",
                {
                    "id": basic_http_response.get("id"),
                    "model": basic_http_response.get("model"),
                    "status": basic_http_response.get("status"),
                },
            )
            print_key_takeaway(
                "The response body contains message output that application code can extract as text."
            )
        except Exception as exc:
            handle_example_error("Text generation", exc)

        sdk_text_payload = {
            "model": MODEL_ID,
            "input": "Write a three-sentence overview for a developer building a BrightCart support assistant with the Responses API.",
            "reasoning": {"effort": "low"},
            "max_output_tokens": 1024,
            "store": False,
        }

        print_request_shape(sdk_text_payload)
        try:
            text_response = create_response(**sdk_text_payload)
            sdk_text = output_text(text_response).strip()
            require(sdk_text, "SDK text response did not return output text.")
            record_check("Text generation", "pass", summarize_response(text_response))
            record_check("Reasoning effort", "pass", summarize_response(text_response))
            record_response("SDK text generation", "text", sdk_text)
            print_labeled_text("Result", sdk_text)
            print_response_summary(text_response)
            print_key_takeaway(
                "The SDK returns a response object with text, status, token usage, and output item metadata."
            )
        except Exception as exc:
            handle_example_error(["Text generation", "Reasoning effort"], exc)

        lifecycle_payload = {
            "model": MODEL_ID,
            "input": (
                "BrightCart is building a support assistant for delayed replacement orders. "
                "Return exactly three labeled plain-text lines: goal, data needed, and human-review rule. Do not use leading hyphens or bold text."
            ),
            "max_output_tokens": 1024,
            "store": True,
        }

        print_request_shape(lifecycle_payload)
        try:
            lifecycle_response = create_response(**lifecycle_payload)
            remember_stored_response(lifecycle_response)
            retrieved_response = retrieve_response(lifecycle_response.id)
            retrieved_summary = summarize_response(retrieved_response)
            retrieved_text = output_text(retrieved_response).strip()
            require(retrieved_text, "Retrieved response did not contain text output.")

            lifecycle_status = (
                "pass"
                if retrieved_summary.get("status") in {None, "completed"}
                else "warn"
            )
            record_check("Responses lifecycle", lifecycle_status, retrieved_response.id)
            record_check("Response schema", "pass", retrieved_summary)
            record_check(
                "Usage metadata",
                "pass" if retrieved_summary.get("total_tokens") is not None else "warn",
                retrieved_summary,
            )
            record_response("Create and retrieve response", "text", retrieved_text)

            print_labeled_text("Result", retrieved_text)
            print_labeled_json(
                "Created response summary", summarize_response(lifecycle_response)
            )
            print_response_summary(retrieved_summary)
            print_key_takeaway(
                "store=True lets an application retrieve the response later by ID with usage metadata intact."
            )
        except Exception as exc:
            handle_example_error(
                ["Responses lifecycle", "Response schema", "Usage metadata"], exc
            )

        control_payload = {
            "model": MODEL_ID,
            "input": (
                "For the BrightCart support assistant, explain prompt caching in exactly two labeled plain-text lines: "
                "one latency benefit and one consistency benefit."
            ),
            "reasoning": {"effort": "low"},
            "prompt_cache_key": "brightcart-support-policy-guide",
            "prompt_cache_retention": PROMPT_CACHE_RETENTION,
            "service_tier": "auto",
            "max_output_tokens": 1024,
            "store": False,
        }

        print_request_shape(control_payload)
        try:
            control_response = create_response(**control_payload)
            control_summary = summarize_response(control_response)
            control_text = output_text(control_response).strip()
            require(control_text, "Control response did not return text.")
            status = (
                "pass"
                if control_summary.get("status") in {None, "completed"}
                else "warn"
            )
            record_check(
                "Prompt caching",
                "pass"
                if control_summary.get("cached_input_tokens") is not None
                else "warn",
                control_summary,
            )
            record_check(
                "Service tier",
                "pass" if control_summary.get("service_tier") is not None else "warn",
                control_summary,
            )
            record_check("Reasoning effort", status, control_summary)
            record_response(
                "Service tier and prompt cache request", "text", control_text
            )
            print_labeled_text("Result", control_text)
            print_response_summary(control_summary)
            print_key_takeaway(
                "Model controls travel with the same request as normal input, while returned metadata can vary by endpoint."
            )
        except Exception as exc:
            handle_example_error(
                ["Prompt caching", "Service tier", "Reasoning effort"], exc
            )

    def structured_output():
        support_triage_schema = {
            "type": "object",
            "properties": {
                "ticket_id": {"type": "string"},
                "category": {
                    "type": "string",
                    "enum": [
                        "delivery_delay",
                        "return_exchange",
                        "damaged_item",
                        "billing",
                        "account",
                    ],
                },
                "priority": {
                    "type": "string",
                    "enum": ["low", "medium", "high", "urgent"],
                },
                "customer_sentiment": {"type": "string"},
                "summary": {"type": "string"},
                "required_actions": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 2,
                },
                "escalation_needed": {"type": "boolean"},
            },
            "required": [
                "ticket_id",
                "category",
                "priority",
                "customer_sentiment",
                "summary",
                "required_actions",
                "escalation_needed",
            ],
            "additionalProperties": False,
        }

        structured_payload = {
            "model": MODEL_ID,
            "input": (
                "Support ticket TICKET-7429: Maya Chen says ORDER-8831 is a replacement for a damaged standing desk. "
                "The replacement is two days late, the carrier scan has not moved, and she needs the desk before Monday. "
                "She asks for a supervisor callback and refund options. Triage this ticket for the next support agent."
            ),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "support_ticket_triage",
                    "strict": True,
                    "schema": support_triage_schema,
                }
            },
            "max_output_tokens": 1024,
            "store": False,
        }

        print_request_shape(structured_payload)
        print_key_takeaway(
            "The schema is part of the request and defines the fields the next step validates."
        )

        print_request_shape(structured_payload)
        try:
            structured_response = create_response(**structured_payload)
            raw_structured_text = output_text(structured_response).strip()
            try:
                structured_payload_result = validate_support_triage(
                    json.loads(raw_structured_text)
                )
                record_check("Structured Outputs", "pass", structured_payload_result)
                record_response(
                    "Structured ticket triage", "json", structured_payload_result
                )
                print_labeled_json("Result", structured_payload_result)
            except json.JSONDecodeError as e:
                raise ValueError(f"Invalid JSON: {e}") from e
            except Exception as parse_exc:
                record_check(
                    "Structured Outputs",
                    "warn",
                    {
                        "message": "Response did not match the expected schema shape.",
                        "text_sample": raw_structured_text[:600],
                        "error": str(parse_exc),
                    },
                )
                print_labeled_text(
                    "Result",
                    "The request completed, but the returned text did not match the expected schema shape.",
                )
                print_wrapped(raw_structured_text[:1200])
            print_response_summary(structured_response)
            print_key_takeaway(
                "Schema-constrained output gives application code a predictable JSON object to parse and validate."
            )
        except Exception as exc:
            handle_example_error("Structured Outputs", exc)

        json_mode_payload = {
            "model": MODEL_ID,
            "input": (
                "Return JSON for a support chat handoff with keys customer_name, order_id, issue_summary, next_step, "
                "and metrics_to_watch. Context: Maya Chen asks about delayed replacement order ORDER-8831; the carrier scan is stale. "
                "metrics_to_watch should be an array."
            ),
            "text": {"format": {"type": "json_object"}},
            "max_output_tokens": 1024,
            "store": False,
        }

        print_request_shape(json_mode_payload)
        try:
            json_mode_response = create_response(**json_mode_payload)
            payload = json.loads(output_text(json_mode_response).strip())
            require(
                {
                    "customer_name",
                    "order_id",
                    "issue_summary",
                    "next_step",
                    "metrics_to_watch",
                }.issubset(payload),
                "JSON mode response missed required keys.",
            )
            record_check("JSON mode", "pass", payload)
            record_response("JSON support handoff", "json", payload)
            print_labeled_json("Result", payload)
            print_response_summary(json_mode_response)
            print_key_takeaway(
                "JSON mode is useful when valid JSON is enough and a strict schema is not required."
            )
        except Exception as exc:
            handle_example_error("JSON mode", exc)

        verbosity_prompt = (
            "Explain BrightCart's delayed-replacement policy to a new support agent."
        )
        compact_payload = {
            "model": MODEL_ID,
            "input": verbosity_prompt + " Reply in one sentence under 35 words.",
            "text": {"verbosity": "low"},
            "max_output_tokens": 1024,
            "store": False,
        }
        detailed_payload = {
            "model": MODEL_ID,
            "input": verbosity_prompt
            + " Reply in exactly three numbered plain-text lines, each under 18 words. Do not use leading hyphens or bold text.",
            "text": {"verbosity": "high"},
            "max_output_tokens": 1024,
            "store": False,
        }

        print_labeled_json(
            "Request shape",
            {
                "compact": redact_payload(compact_payload),
                "detailed": redact_payload(detailed_payload),
            },
        )
        try:
            compact_response = create_response(**compact_payload)
            detailed_response = create_response(**detailed_payload)
            compact_guidance_text = output_text(compact_response).strip()
            detailed_guidance_text = output_text(detailed_response).strip()
            require(
                compact_guidance_text and detailed_guidance_text,
                "Verbosity responses did not return text.",
            )
            compact_summary = summarize_response(compact_response)
            detailed_summary = summarize_response(detailed_response)
            status = (
                "pass"
                if compact_summary.get("status") in {None, "completed"}
                and detailed_summary.get("status") in {None, "completed"}
                else "warn"
            )
            record_check(
                "Verbosity",
                status,
                {
                    "compact_chars": len(compact_guidance_text),
                    "detailed_chars": len(detailed_guidance_text),
                },
            )
            record_response("Compact policy guidance", "text", compact_guidance_text)
            record_response("Detailed policy guidance", "text", detailed_guidance_text)
            print_labeled_text("Result: compact guidance", compact_guidance_text)
            print_labeled_text("Result: detailed guidance", detailed_guidance_text)
            verbosity_summary = pd.DataFrame(
                [
                    {"request": "compact", **compact_summary},
                    {"request": "detailed", **detailed_summary},
                ]
            )
            print_label("Response summary")
            display_wrapped_table(verbosity_summary, max_col_width_px=420)
            print_key_takeaway(
                "Verbosity controls tune the answer style while the prompt still bounds the output."
            )
        except Exception as exc:
            handle_example_error("Verbosity", exc)

    def tool_calls():
        function_tools = [
            {
                "type": "function",
                "name": "get_order_status",
                "description": "Look up a sample BrightCart order status.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "order_id": {
                            "type": "string",
                            "description": "An order ID such as ORDER-8831.",
                        }
                    },
                    "required": ["order_id"],
                    "additionalProperties": False,
                },
                "strict": True,
            },
            {
                "type": "function",
                "name": "get_customer_profile",
                "description": "Look up sample customer context for a BrightCart support interaction.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "customer_id": {
                            "type": "string",
                            "description": "A customer ID such as CUST-1042.",
                        }
                    },
                    "required": ["customer_id"],
                    "additionalProperties": False,
                },
                "strict": True,
            },
        ]

        print("Sample function tools:")
        print_json([tool["name"] for tool in function_tools])
        print("\nSample order lookup:")
        print_json(get_order_status("ORDER-8831"))

        function_input = [
            {
                "role": "user",
                "content": "Use get_order_status for ORDER-8831, then explain the next best action for the support agent in two labeled plain-text lines. Do not use leading hyphens or bold text.",
            }
        ]
        order_status_tool = [
            tool for tool in function_tools if tool["name"] == "get_order_status"
        ]
        function_request = {
            "model": MODEL_ID,
            "input": function_input,
            "tools": order_status_tool,
            "tool_choice": "required",
            "max_output_tokens": 1024,
            "store": False,
        }

        def create_tool_plan_with_auto_fallback(
            request: dict[str, Any],
        ) -> tuple[Any, str]:
            try:
                return create_response(**request), str(request.get("tool_choice"))
            except Exception as first_exc:
                fallback_request = {**request, "tool_choice": "auto"}
                try:
                    return create_response(**fallback_request), "auto"
                except Exception:
                    raise first_exc from None

        print_request_shape(function_request)
        try:
            function_plan, tool_choice_used = create_tool_plan_with_auto_fallback(
                function_request
            )
            function_calls = [
                item
                for item in response_items(function_plan)
                if item.get("type") == "function_call"
            ]

            if function_calls:
                function_call = function_calls[0]
                function_args = json.loads(function_call["arguments"])
                require(
                    function_args.get("order_id") == "ORDER-8831",
                    f"Unexpected function arguments: {function_args}",
                )
                tool_output = dispatch_tool_call(function_call)
                final_response = create_response(
                    model=MODEL_ID,
                    input=function_input
                    + response_items(function_plan)
                    + [tool_output],
                    tools=order_status_tool,
                    max_output_tokens=1024,
                    store=False,
                )
                final_answer = output_text(final_response).strip()
                tool_output_payload = json.loads(tool_output["output"])
                record_check(
                    "Function calling",
                    "pass",
                    {"tool_choice_used": tool_choice_used, "arguments": function_args},
                )
                record_response("Order-status tool answer", "text", final_answer)
                print_labeled_json("Result: tool arguments", function_args)
                print_labeled_json("Result: tool output", tool_output_payload)
                print_labeled_text("Result: final model answer", final_answer)
                print_response_summary(final_response)
                print_key_takeaway(
                    "Function calling separates model-selected arguments from application-executed business logic."
                )
            else:
                fallback_order = get_order_status("ORDER-8831")
                fallback_prompt = (
                    "The model response did not include a function_call item. Use this application lookup result "
                    "to answer in two labeled plain-text lines without leading hyphens or bold text: "
                    + json.dumps(fallback_order)
                )
                final_response = create_response(
                    model=MODEL_ID,
                    input=function_input
                    + [{"role": "user", "content": fallback_prompt}],
                    max_output_tokens=1024,
                    store=False,
                )
                final_answer = output_text(final_response).strip()
                returned_item_types = [
                    item.get("type") for item in response_items(function_plan)
                ]
                record_check(
                    "Function calling",
                    "warn",
                    {
                        "tool_choice_used": tool_choice_used,
                        "returned_item_types": returned_item_types,
                    },
                )
                record_response(
                    "Order-status local fallback answer", "text", final_answer
                )
                print_labeled_json(
                    "Result: returned output item types", returned_item_types
                )
                print_labeled_json("Result: local tool output", fallback_order)
                print_labeled_text("Result: final model answer", final_answer)
                print_response_summary(final_response)
                print_key_takeaway(
                    "The local lookup keeps the function-calling pattern understandable even when the model returns text."
                )
        except Exception as exc:
            handle_example_error("Function calling", exc)

        parallel_input = [
            {
                "role": "user",
                "content": "Use get_order_status for ORDER-8831 and ORDER-2044, then summarize whether Maya has one shipping problem or multiple active shipping problems in two labeled plain-text lines. Do not use leading hyphens or bold text.",
            }
        ]
        parallel_request = {
            "model": MODEL_ID,
            "input": parallel_input,
            "tools": function_tools,
            "tool_choice": "auto",
            "parallel_tool_calls": True,
            "max_output_tokens": 1024,
            "store": False,
        }

        print_request_shape(parallel_request)
        try:
            parallel_plan = create_response(**parallel_request)
            parallel_calls = [
                item
                for item in response_items(parallel_plan)
                if item.get("type") == "function_call"
            ]
            parallel_outputs = [dispatch_tool_call(call) for call in parallel_calls]
            parallel_order_ids = [
                json.loads(call["arguments"]).get("order_id")
                for call in parallel_calls
                if call.get("name") == "get_order_status"
            ]
            expected_order_ids = ["ORDER-8831", "ORDER-2044"]
            missing_order_ids = [
                order_id
                for order_id in expected_order_ids
                if order_id not in set(parallel_order_ids)
            ]

            if not missing_order_ids:
                parallel_final = create_response(
                    model=MODEL_ID,
                    input=parallel_input
                    + response_items(parallel_plan)
                    + parallel_outputs,
                    tools=function_tools,
                    max_output_tokens=1024,
                    store=False,
                )
                parallel_answer = output_text(parallel_final).strip()
                record_check(
                    "Parallel tool calls",
                    "pass",
                    {
                        "tool_call_count": len(parallel_calls),
                        "order_ids": parallel_order_ids,
                    },
                )
                record_response("Parallel order lookup answer", "text", parallel_answer)
                print_labeled_json(
                    "Result: tool calls",
                    {
                        "tool_call_count": len(parallel_calls),
                        "order_ids": parallel_order_ids,
                    },
                )
                print_labeled_text("Result: final model answer", parallel_answer)
                print_response_summary(parallel_final)
                print_key_takeaway(
                    "Parallel tool calls let the model request multiple lookups, while the application still controls execution."
                )
            else:
                fallback_orders = [
                    get_order_status(order_id) for order_id in expected_order_ids
                ]
                fallback_prompt = (
                    "The model did not request every expected order lookup. Use these application lookup results "
                    "to answer in two labeled plain-text lines without leading hyphens or bold text: "
                    + json.dumps(fallback_orders)
                )
                parallel_final = create_response(
                    model=MODEL_ID,
                    input=parallel_input
                    + [{"role": "user", "content": fallback_prompt}],
                    max_output_tokens=1024,
                    store=False,
                )
                parallel_answer = output_text(parallel_final).strip()
                record_check(
                    "Parallel tool calls",
                    "warn",
                    {
                        "returned_order_ids": parallel_order_ids,
                        "missing_order_ids": missing_order_ids,
                    },
                )
                record_response(
                    "Parallel order lookup fallback answer", "text", parallel_answer
                )
                print_labeled_json(
                    "Result: returned tool calls",
                    {
                        "tool_call_count": len(parallel_calls),
                        "order_ids": parallel_order_ids,
                    },
                )
                print_labeled_json("Result: local tool outputs", fallback_orders)
                print_labeled_text("Result: final model answer", parallel_answer)
                print_response_summary(parallel_final)
                print_key_takeaway(
                    "Local lookup outputs keep the parallel-tool pattern understandable if not every call is returned."
                )
        except Exception as exc:
            handle_example_error("Parallel tool calls", exc)

        custom_tools = [
            {
                "type": "custom",
                "name": "normalize_support_note",
                "description": "Normalize a freeform support note written by an agent. Input is plain text.",
                "format": {"type": "text"},
            }
        ]

        def normalize_support_note_text(note: str) -> str:
            fields = [part.strip().upper() for part in note.split("|")]
            labels = [
                "ORDER_ID",
                "CUSTOMER_ID",
                "ISSUE",
                "CUSTOMER_REQUEST",
                "POLICY_OPTION",
            ]
            return "\n".join(
                f"{label}: {value}"
                for label, value in zip(labels, fields, strict=False)
                if value
            )

        support_note = "order-8831 | cust-1042 | replacement delayed | customer wants supervisor | offer expedited replacement or 15% concession"
        custom_input = [
            {
                "role": "user",
                "content": (
                    "Call normalize_support_note with this exact note. Do not answer directly; "
                    f"send the note to the custom tool: {support_note}"
                ),
            }
        ]
        custom_request = {
            "model": MODEL_ID,
            "input": custom_input,
            "tools": custom_tools,
            "tool_choice": {"type": "custom", "name": "normalize_support_note"},
            "max_output_tokens": 1024,
            "store": False,
        }

        print_request_shape(custom_request)
        print_labeled_text(
            "Result: local fallback normalization",
            normalize_support_note_text(support_note),
        )
        try:
            custom_plan = create_response(**custom_request)
            returned_item_types = [
                item.get("type") for item in response_items(custom_plan)
            ]
            try:
                custom_call = first_output_item(custom_plan, "custom_tool_call")
                if custom_call is None:
                    raise LookupError("No custom_tool_call item returned.")
                tool_input = custom_call.get("input", "").strip()
                normalized_note = normalize_support_note_text(tool_input)
                record_check(
                    "Custom tools",
                    "pass",
                    {
                        "output_item_types": returned_item_types,
                        "normalized_note": normalized_note,
                    },
                )
                record_response("Normalized support note", "text", normalized_note)
                print_labeled_json(
                    "Result: returned output item types", returned_item_types
                )
                print_labeled_text("Result: custom tool input", tool_input)
                print_labeled_text(
                    "Result: application-owned normalized output", normalized_note
                )
            except LookupError:
                fallback_text = (
                    output_text(custom_plan).strip() or "No text content was returned."
                )
                normalized_note = normalize_support_note_text(support_note)
                record_check(
                    "Custom tools",
                    "warn",
                    {
                        "expected": "custom_tool_call item named normalize_support_note",
                        "actual_output_item_types": returned_item_types,
                        "meaning": "The model response did not include a custom-tool invocation, so the application fallback normalization is shown for teaching.",
                    },
                )
                record_response("Custom tool text fallback", "text", fallback_text)
                record_response(
                    "Application-owned normalization fallback", "text", normalized_note
                )
                print_labeled_json(
                    "Result: returned output item types",
                    returned_item_types or ["no typed output items returned"],
                )
                print_labeled_text("Result: model text response", fallback_text)
                print_labeled_text(
                    "Result: application-owned normalization", normalized_note
                )
            print_response_summary(custom_plan)
            print_key_takeaway(
                "Custom tools are useful when the application owns a freeform parsing or execution step."
            )
        except Exception as exc:
            handle_example_error("Custom tools", exc)

    def direct_file():
        file_lines = [
            "BrightCart support transcript",
            "Ticket: TICKET-7429",
            "Customer: Maya Chen",
            "Order: ORDER-8831",
            "Product: Standing desk replacement",
            "Issue: Replacement for a damaged item is delayed and carrier scan has not moved",
            "Customer request: Supervisor callback and refund options",
            "Policy options: expedited replacement or 15% concession with agent approval after 48-hour delay",
        ]
        file_text = "\n".join(file_lines)
        pdf_data = base64.b64encode(make_simple_pdf(file_lines)).decode("utf-8")

        expected_direct_file_fields = {
            "ticket_id": "TICKET-7429",
            "customer": "Maya Chen",
            "order_id": "ORDER-8831",
            "product": "Standing desk replacement",
        }

        direct_file_request = {
            "model": MODEL_ID,
            "input": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_file",
                            "filename": "brightcart-support-transcript.pdf",
                            "file_data": f"data:application/pdf;base64,{pdf_data}",
                        },
                        {
                            "type": "input_text",
                            "text": (
                                "Read the attached PDF support transcript and return JSON with keys "
                                "ticket_id, customer, order_id, product, issue, requested_resolution, and policy_options. "
                                "Use exact values from the file. Do not return null for fields that are present in the file."
                            ),
                        },
                    ],
                }
            ],
            "text": {"format": {"type": "json_object"}},
            "max_output_tokens": 1024,
            "store": False,
        }

        print_labeled_text("Result: PDF transcript preview", file_text)
        print_request_shape(direct_file_request)
        print_labeled_json("Result: expected fields", expected_direct_file_fields)
        try:
            direct_file_response = create_response(**direct_file_request)
            raw_direct_file_output = output_text(direct_file_response).strip()
            try:
                direct_file_payload = json.loads(raw_direct_file_output)
                missing_or_empty = [
                    key
                    for key, expected in expected_direct_file_fields.items()
                    if str(direct_file_payload.get(key, "")).strip().lower()
                    != expected.lower()
                ]
                null_fields = [
                    key
                    for key, value in direct_file_payload.items()
                    if value in {None, "", []}
                ]
                if missing_or_empty or null_fields:
                    record_check(
                        "Direct file inputs",
                        "warn",
                        {
                            "message": "The request completed, but the model did not extract the expected values from the attached PDF.",
                            "missing_or_unexpected_fields": missing_or_empty,
                            "empty_fields": null_fields,
                            "payload": direct_file_payload,
                        },
                    )
                    record_response(
                        "Support transcript extraction returned by model",
                        "json",
                        direct_file_payload,
                    )
                    print_labeled_text(
                        "Result",
                        "The request completed, but the model did not extract the expected values from the attached PDF.",
                    )
                    print_labeled_json("Result: returned JSON", direct_file_payload)
                else:
                    record_check("Direct file inputs", "pass", direct_file_payload)
                    record_response(
                        "Support transcript extraction", "json", direct_file_payload
                    )
                    print_labeled_json("Result", direct_file_payload)
            except Exception as parse_exc:
                record_check(
                    "Direct file inputs",
                    "warn",
                    {
                        "message": "The request completed, but the response was not valid JSON.",
                        "text_sample": raw_direct_file_output[:600],
                        "error": str(parse_exc),
                    },
                )
                record_response(
                    "Support transcript extraction text",
                    "text",
                    raw_direct_file_output[:1200],
                )
                print_labeled_text("Result", raw_direct_file_output[:1200])
            print_response_summary(direct_file_response)
            print_key_takeaway(
                "Direct file input is useful when the file should be read in the current request context."
            )
        except Exception as exc:
            handle_example_error("Direct file inputs", exc)

    def conversation_state():
        promised_delivery = (date.today() + timedelta(days=2)).isoformat()
        stateful_seed_input = (
            f"Customer Maya Chen opened ticket TICKET-4812 about order ORDER-8831. "
            "The item is a standing desk replacement for a damaged delivery. "
            f"The promised delivery date is {promised_delivery}, but the carrier scan has not moved in 36 hours. "
            "Customer sentiment is frustrated because this is the second attempt. "
            "Support policy says to offer expedited replacement or a 15% concession if the delay exceeds 48 hours. "
            "Escalation owner is Tier 2 Returns."
        )
        stateful_followup_input = "Return five labeled lines: ticket ID, order ID, customer name, issue, and next best action."
        stateful_request_shape = {
            "model": MODEL_ID,
            "input": stateful_followup_input,
            "previous_response_id": "<response-id-from-prior-stored-turn>",
            "max_output_tokens": 1024,
            "store": False,
        }

        print_request_shape(stateful_request_shape)
        try:
            stateful_turn_1 = create_response(
                model=MODEL_ID,
                input=stateful_seed_input,
                max_output_tokens=1024,
                store=True,
            )
            remember_stored_response(stateful_turn_1)
            stateful_turn_2 = create_response(
                model=MODEL_ID,
                input=stateful_followup_input,
                previous_response_id=stateful_turn_1.id,
                max_output_tokens=1024,
                store=False,
            )
            text = output_text(stateful_turn_2).strip()
            require(
                "order-8831" in text.lower() or "maya" in text.lower(),
                "Stateful continuation response missed expected support context.",
            )
            record_check("Stateful continuation", "pass", stateful_turn_1.id)
            record_response("Stateful support handoff", "text", text)
            print_labeled_text("Result", text)
            print_response_summary(stateful_turn_2)
            print_key_takeaway(
                "previous_response_id lets a follow-up use stored context without resending the full prior turn."
            )
        except Exception as exc:
            handle_example_error("Stateful continuation", exc)

        stateless_history = [
            {
                "role": "user",
                "content": "Support chat TICKET-3920: Customer Jordan Lee says ORDER-7718 arrived with a cracked monitor stand.",
            },
            {
                "role": "assistant",
                "content": "Captured damaged-item issue for ORDER-7718 and asked for preferred resolution.",
            },
            {
                "role": "user",
                "content": "Jordan wants a replacement shipped this week and asks whether the damaged item must be returned first.",
            },
        ]
        stateless_payload = {
            "model": MODEL_ID,
            "input": stateless_history
            + [
                {
                    "role": "user",
                    "content": "Summarize this support chat for the next agent in five labeled plain-text lines. Do not use leading hyphens or bold text.",
                }
            ],
            "max_output_tokens": 1024,
            "store": False,
        }

        print_request_shape(stateless_payload)
        try:
            stateless_response = create_response(**stateless_payload)
            stateless_text = output_text(stateless_response).strip()
            require(
                stateless_text, "Stateless continuation response did not return text."
            )
            record_check(
                "Stateless continuation", "pass", summarize_response(stateless_response)
            )
            record_response("Stateless support handoff", "text", stateless_text)
            print_labeled_text("Result", stateless_text)
            print_response_summary(stateless_response)
            print_key_takeaway(
                "Stateless continuation sends the relevant history with each request when the application owns conversation storage."
            )
        except Exception as exc:
            handle_example_error("Stateless continuation", exc)

        encrypted_history = [
            {
                "role": "user",
                "content": "For a customer-support assistant handling names, order IDs, and refund context, compare stateful and stateless continuation in two sentences.",
            }
        ]
        encrypted_turn_payload = {
            "model": MODEL_ID,
            "input": encrypted_history,
            "reasoning": {"effort": "medium"},
            "include": ["reasoning.encrypted_content"],
            "max_output_tokens": 1024,
            "store": False,
        }

        print_request_shape(encrypted_turn_payload)
        try:
            encrypted_turn_1 = create_response(**encrypted_turn_payload)
            encrypted_turn_2 = create_response(
                model=MODEL_ID,
                input=encrypted_history
                + response_items(encrypted_turn_1)
                + [
                    {
                        "role": "user",
                        "content": "Based on the prior reasoning context, recommend one approach for a regulated support workflow in two labeled plain-text lines. Do not use leading hyphens or bold text.",
                    }
                ],
                max_output_tokens=1024,
                store=False,
            )
            reasoning_items = [
                item
                for item in response_items(encrypted_turn_1)
                if item.get("type") == "reasoning"
            ]
            has_encrypted_content = any(
                item.get("encrypted_content") for item in reasoning_items
            )
            record_check(
                "Encrypted reasoning",
                "pass",
                {
                    "encrypted_content_returned": has_encrypted_content,
                    "reasoning_item_count": len(reasoning_items),
                },
            )
            encrypted_answer = output_text(encrypted_turn_2).strip()
            record_response("State strategy recommendation", "text", encrypted_answer)
            print_labeled_json(
                "Result: reasoning metadata",
                {
                    "returned_item_types": [
                        item.get("type") for item in response_items(encrypted_turn_1)
                    ],
                    "encrypted_reasoning_content_returned": has_encrypted_content,
                },
            )
            print_labeled_text("Result: follow-up answer", encrypted_answer)
            print_response_summary(encrypted_turn_2)
            print_key_takeaway(
                "Encrypted reasoning content can be carried forward where supported without exposing hidden reasoning text."
            )
        except Exception as exc:
            handle_example_error("Encrypted reasoning", exc)

    def caching():
        base_support_policy = [
            "BrightCart support policy:",
            "1. Be empathetic, concise, and specific about the customer's order.",
            "2. Do not promise refunds, credits, or delivery dates unless the policy context supports it.",
            "3. For damaged-item replacements, check replacement status before offering concessions.",
            "4. If a replacement delay exceeds 48 hours, offer expedited replacement or a 15% concession subject to agent approval.",
        ]
        policy_reference_paragraph = (
            "Expanded cacheable policy context: BrightCart agents should identify the customer, order ID, replacement status, "
            "carrier scan age, promised delivery window, item category, prior concessions, and supervisor approval needs before "
            "drafting a customer-facing answer. The assistant should preserve a calm tone, avoid unsupported promises, separate "
            "confirmed facts from assumptions, recommend one clear next action, and document why any escalation, expedited "
            "replacement, or concession is appropriate. Repeated policy context like this is intentionally stable across many "
            "requests so prompt caching can reuse the prefix when the same cache key is supplied."
        )
        expanded_policy_context = "\n".join(
            f"Policy reference paragraph {idx + 1}: {policy_reference_paragraph}"
            for idx in range(32)
        )
        stable_support_policy = "\n".join(
            base_support_policy + [expanded_policy_context]
        )
        cache_input = [
            {"role": "system", "content": stable_support_policy},
            {
                "role": "user",
                "content": "Draft a two-sentence agent reply for Maya Chen about delayed replacement order ORDER-8831.",
            },
        ]
        estimated_cache_input_words = len(json.dumps(cache_input).split())
        require(
            estimated_cache_input_words > 2048,
            f"Prompt-cache input should be over 2048 words; found {estimated_cache_input_words}.",
        )
        cache_payload = {
            "model": MODEL_ID,
            "input": cache_input,
            "prompt_cache_key": "brightcart-support-policy-v1",
            "prompt_cache_retention": PROMPT_CACHE_RETENTION,
            "max_output_tokens": 1024,
            "store": False,
        }

        print_request_shape(cache_payload)
        print_labeled_json(
            "Prompt-cache input size",
            {
                "estimated_input_words": estimated_cache_input_words,
                "target_minimum_tokens": 2048,
            },
        )
        try:
            cache_response_1 = create_response(**cache_payload)
            cache_response_2 = create_response(**cache_payload)
            cache_summary_1 = summarize_response(cache_response_1)
            cache_summary_2 = summarize_response(cache_response_2)
            cache_comparison = pd.DataFrame(
                [
                    {
                        "request": "first",
                        "input_tokens": cache_summary_1.get("input_tokens"),
                        "cached_input_tokens": cache_summary_1.get(
                            "cached_input_tokens"
                        ),
                        "output_tokens": cache_summary_1.get("output_tokens"),
                        "total_tokens": cache_summary_1.get("total_tokens"),
                    },
                    {
                        "request": "second",
                        "input_tokens": cache_summary_2.get("input_tokens"),
                        "cached_input_tokens": cache_summary_2.get(
                            "cached_input_tokens"
                        ),
                        "output_tokens": cache_summary_2.get("output_tokens"),
                        "total_tokens": cache_summary_2.get("total_tokens"),
                    },
                ]
            )
            record_check(
                "Prompt caching",
                "pass"
                if cache_summary_2.get("cached_input_tokens") is not None
                else "warn",
                {"first": cache_summary_1, "second": cache_summary_2},
            )
            cache_reply = output_text(cache_response_2).strip()
            record_response("Prompt-cache token comparison", "table", cache_comparison)
            record_response("Cached support-policy reply", "text", cache_reply)

            print_labeled_text("Result", cache_reply)
            print_labeled_json("First request summary", cache_summary_1)
            print_labeled_json("Second request summary", cache_summary_2)
            print_label("Response summary")
            display_wrapped_table(cache_comparison, max_col_width_px=260)
            print_key_takeaway(
                "cached_input_tokens is the metadata field to inspect for prompt-cache reuse."
            )
        except Exception as exc:
            handle_example_error("Prompt caching", exc)

    def background():
        backlog = """
        Same-day BrightCart support backlog:
        1. 18 delayed-order contacts, mostly from the West Coast distribution lane.
        2. 7 damaged-item replacement contacts; 3 mention replacement delays.
        3. 5 return-window exception requests after holiday promotions.
        """.strip()
        background_payload = {
            "model": MODEL_ID,
            "input": f"Return exactly three labeled plain-text lines for a support-manager summary: theme, risk, next action. Keep each line under 12 words. Do not use leading hyphens or bold text.\n\n{backlog}",
            "background": True,
            "max_output_tokens": 1024,
            "store": True,
        }

        print_request_shape(background_payload)
        try:
            background_response = create_response(**background_payload)
            remember_stored_response(background_response)
            status_history = [getattr(background_response, "status", None)]
            for _ in range(15):
                if getattr(background_response, "status", None) not in {
                    "queued",
                    "in_progress",
                }:
                    break
                time.sleep(2)
                background_response = retrieve_response(background_response.id)
                status_history.append(getattr(background_response, "status", None))
            background_summary = summarize_response(background_response)
            manager_summary = output_text(background_response).strip()
            require(manager_summary, "Background response did not return text.")
            status = (
                "pass"
                if background_summary.get("status") in {None, "completed"}
                else "warn"
            )
            record_check(
                "Background mode",
                status,
                {
                    "status_history": status_history,
                    "id": getattr(background_response, "id", None),
                    "final_status": background_summary.get("status"),
                },
            )
            record_response("Background manager summary", "text", manager_summary)
            print_labeled_json("Result: status history", status_history)
            print_labeled_text("Result: manager summary", manager_summary)
            print_response_summary(background_summary)
            print_key_takeaway(
                "Background mode starts work asynchronously and lets the application poll by response ID."
            )
        except Exception as exc:
            handle_example_error("Background mode", exc)

        compaction_note = {
            "feature": "Compaction",
            "how_to_apply": "Summarize older support turns into durable facts, open questions, policy constraints, and next actions before continuing the workflow.",
            "brightcart_example": {
                "durable_facts": [
                    "Customer Maya Chen",
                    "ORDER-8831",
                    "replacement delayed",
                    "carrier scan stale",
                ],
                "policy_constraints": [
                    "Do not promise refund without eligibility",
                    "Offer expedited replacement or 15% concession after 48-hour delay with approval",
                ],
                "next_action": "Check latest carrier scan and supervisor callback status.",
            },
        }
        record_check("Compaction", "documented", compaction_note)
        record_response("Compacted support context", "json", compaction_note)
        print_json(compaction_note)

    def runtime_checks():
        def infer_region_from_base_url(base_url: str) -> str | None:
            host = normalize_base_url(base_url).replace("https://", "").split("/")[0]
            for part in host.split("."):
                if part.count("-") >= 2 and any(char.isdigit() for char in part):
                    return part
            return None

        def percentile(values: list[float], pct: float) -> float | None:
            if not values:
                return None
            ordered = sorted(values)
            index = min(
                len(ordered) - 1, max(0, round((pct / 100) * (len(ordered) - 1)))
            )
            return round(ordered[index], 3)

        operations_features = [
            "Latency runtime example",
            "Throughput runtime example",
            "Reliability runtime example",
            "Region check",
        ]
        operations_payload = {
            "model": MODEL_ID,
            "input": "Reply with one short customer-support sentence.",
            "service_tier": "auto",
            "max_output_tokens": 1024,
            "store": False,
        }

        print_request_shape(operations_payload)
        if not RUN_RESPONSIVENESS_CHECK:
            record_check(
                "Endpoint responsiveness",
                "skipped",
                "BEDROCK_RESPONSIVENESS_CHECK is disabled.",
            )
            print_labeled_text("Result", "Responsiveness check disabled.")
        else:
            prompts = [
                "Reply in one short sentence: apologize for a delayed replacement order.",
                "Reply with one metric name for support-assistant quality.",
                "Reply in one short sentence: hand off a return exception to a supervisor.",
            ]
            samples = []
            for prompt in prompts:
                started = time.perf_counter()
                try:
                    response = create_response(
                        model=MODEL_ID,
                        input=prompt,
                        service_tier="auto",
                        max_output_tokens=1024,
                        store=False,
                    )
                    elapsed = time.perf_counter() - started
                    summary = summarize_response(response)
                    text = output_text(response).strip()
                    samples.append(
                        {
                            "ok": bool(text),
                            "latency_seconds": round(elapsed, 3),
                            "output_tokens": summary.get("output_tokens") or 0,
                            "total_tokens": summary.get("total_tokens") or 0,
                            "status": summary.get("status"),
                            "sample_output": text[:140],
                        }
                    )
                except Exception as exc:
                    elapsed = time.perf_counter() - started
                    samples.append(
                        {
                            "ok": False,
                            "latency_seconds": round(elapsed, 3),
                            "error": describe_api_error(exc),
                        }
                    )

            successes = [sample for sample in samples if sample["ok"]]
            completed = [
                sample
                for sample in successes
                if sample.get("status") in {None, "completed"}
            ]
            latencies = [sample["latency_seconds"] for sample in successes]
            responsiveness_summary = {
                "region_hint": infer_region_from_base_url(BASE_URL),
                "base_url_host": normalize_base_url(BASE_URL)
                .replace("https://", "")
                .split("/")[0],
                "sample_count": len(samples),
                "success_rate": len(successes) / len(samples) if samples else 0,
                "completed_rate": len(completed) / len(samples) if samples else 0,
                "avg_latency_seconds": round(sum(latencies) / len(latencies), 3)
                if latencies
                else None,
                "p50_latency_seconds": percentile(latencies, 50),
                "p90_latency_seconds": percentile(latencies, 90),
                "total_output_tokens": sum(
                    sample.get("output_tokens", 0) for sample in samples
                ),
                "total_tokens": sum(
                    sample.get("total_tokens", 0) for sample in samples
                ),
            }
            status = (
                "pass"
                if len(successes) == len(samples) and len(completed) == len(samples)
                else "warn"
            )
            for feature in operations_features:
                record_check(feature, status, responsiveness_summary)
            record_response(
                "Endpoint responsiveness summary",
                "json",
                {**responsiveness_summary, "samples": samples},
            )
            print_labeled_json("Result", responsiveness_summary)
            print_label("Response summary")
            display_wrapped_table(pd.DataFrame(samples), max_col_width_px=360)
            print_key_takeaway(
                "Responsiveness samples are setup checks, not a load test or service-level measurement."
            )

    try:
        preflight()
        text_and_lifecycle()
        structured_output()
        tool_calls()
        direct_file()
        conversation_state()
        caching()
        background()
        runtime_checks()
    finally:
        http.close()
        cleanup_rows = []
        tracked_ids = list(dict.fromkeys(STORED_RESPONSE_IDS))

        if not tracked_ids:
            cleanup_rows.append(
                {
                    "response_id": "none",
                    "status": "no stored responses tracked",
                    "detail": "",
                }
            )
        elif not CLEAN_UP_STORED_RESPONSES:
            for stored_id in tracked_ids:
                cleanup_rows.append(
                    {
                        "response_id": stored_id,
                        "status": "skipped",
                        "detail": "BEDROCK_CLEANUP_STORED_RESPONSES is disabled",
                    }
                )
            record_check("Stored response cleanup", "skipped", cleanup_rows)
        else:
            for stored_id in tracked_ids:
                try:
                    delete_result = delete_response(stored_id)
                    cleanup_rows.append(
                        {
                            "response_id": stored_id,
                            "status": "deleted",
                            "detail": compact_text(to_dict(delete_result), 240),
                        }
                    )
                except Exception as exc:
                    cleanup_rows.append(
                        {
                            "response_id": stored_id,
                            "status": "warn",
                            "detail": describe_api_error(exc),
                        }
                    )
            cleanup_status = (
                "pass"
                if all(row["status"] == "deleted" for row in cleanup_rows)
                else "warn"
            )
            record_check("Stored response cleanup", cleanup_status, cleanup_rows)

        print_label("Stored response cleanup")
        display_wrapped_table(pd.DataFrame(cleanup_rows), max_col_width_px=520)

        client.close()
        summary_df = pd.DataFrame(RESULTS_SUMMARY)
        print_label("Run summary")
        display_wrapped_table(summary_df, max_col_width_px=620)

        print_label("Example responses")
        print_response_gallery()

    if any(check["status"] == "warn" for check in RESULTS_SUMMARY):
        raise SystemExit("Review the warnings above before relying on these results.")


if __name__ == "__main__":
    main()
