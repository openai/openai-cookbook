"""Compare two ways to prompt for a small code edit. Live calls require --live."""

import argparse
import os

from agents.apply_diff import apply_diff
from openai import OpenAI, OpenAIError
from openai.types.responses import Response

MODEL = "gpt-6.3-astra"
PATH = "app/page.tsx"
CLICK = '      <button onClick={() => console.log("clicked")}>Click me</button>'
CANCEL = '      <button onClick={() => console.log("cancel clicked")}>Cancel</button>'
PAGE = f"""export default function Page() {{
  return (
    <div>
{CLICK}
    </div>
  );
}}
"""
PROMPT = f"""In {PATH}, insert a Cancel button immediately after Click me.
Use the same one-line JSX, indentation, attribute and quoting style as Click me.
Log "cancel clicked" when clicked. Keep all other characters unchanged.
Call the provided tool once. The entire file follows.

{PAGE}"""

PATCH = {"type": "apply_patch"}
INSERT = {
    "type": "custom",
    "name": "insert_button",
    "description": (
        "Insert one button after Click me. Supply only the new JSX line, "
        "without indentation or a newline. The tool adds the indentation."
    ),
    "format": {
        "type": "grammar",
        "syntax": "lark",
        "definition": r"""start: "<button " BODY "</button>"
BODY: /[^<\r\n]+/""",
    },
}


def checked_page(response: Response, tool: dict) -> str:
    """Apply one proposal to the fixture only. Never run generated code."""
    if response.status != "completed":
        raise ValueError("Incomplete response")
    calls = [
        item for item in response.output if item.type not in {"message", "reasoning"}
    ]
    if len(calls) != 1:
        raise ValueError("Expected one tool call")
    call = calls[0]
    if tool == PATCH and call.type == "apply_patch_call":
        op = call.operation
        if call.status != "completed" or op.type != "update_file" or op.path != PATH:
            raise ValueError("Expected an update to app/page.tsx")
        result = apply_diff(PAGE, op.diff)
    elif (
        tool == INSERT
        and call.type == "custom_tool_call"
        and call.name == INSERT["name"]
    ):
        result = PAGE.replace(CLICK, f"{CLICK}\n      {call.input}")
    else:
        raise ValueError("Unexpected tool call")

    if result != PAGE.replace(CLICK, f"{CLICK}\n{CANCEL}"):
        raise ValueError("Unexpected page contents")
    return result


def compare(client: OpenAI) -> None:
    for tool in (PATCH, INSERT):
        name = tool.get("name", tool["type"])
        response = client.responses.create(
            model=MODEL,
            input=PROMPT,
            tools=[tool],
            tool_choice="required",
            parallel_tool_calls=False,
            max_output_tokens=2048,
            store=False,
        )
        try:
            checked_page(response, tool)
        except ValueError:
            raise SystemExit(f"{name}: proposal failed validation.") from None
        print(f"{name}: verified one Cancel button and no other changes.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="Make two paid API requests."
    )
    if not parser.parse_args().live:
        print(PROMPT)
        return
    if not os.getenv("OPENAI_API_KEY"):
        parser.error("Set OPENAI_API_KEY to run the live comparison.")
    try:
        with OpenAI(timeout=60, max_retries=0) as client:
            compare(client)
    except OpenAIError as exc:
        raise SystemExit(
            f"{type(exc).__name__}: check API access and model availability."
        ) from None


if __name__ == "__main__":
    main()
