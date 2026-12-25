"""Compare four sets of Responses API instructions on one synthetic question."""

import argparse
import json
import os

from openai import OpenAI, OpenAIError

MODEL = "gpt-6.3-astra"
QUESTION = (
    "Our fictional travel policy says meals are reimbursed up to $75 per day "
    "and require itemized receipts. My only meal today cost $82. "
    "How much can I claim, what should I submit, and when will I be paid?"
)
COMMON = (
    "Use only the policy and facts in the question. Give the amount in dollars, "
    "name the required document and say when information is missing. "
    "Do not invent a payment date. Use plain text."
)
STYLES = {
    "professional": "Write a courteous workplace reply in one short paragraph.",
    "efficient": "Answer in three short lines. Start with the amount. Skip greetings.",
    "fact-based": "Separate evidence from gaps under headings Known and Unknown.",
    "exploratory": (
        "Walk through the calculation, including the uncovered amount. "
        "End with one question the employee could ask the finance team."
    ),
}


def compare(client: OpenAI) -> dict[str, str]:
    answers = {}
    for name, style in STYLES.items():
        response = client.responses.create(
            model=MODEL,
            instructions=f"{COMMON}\n{style}",
            input=QUESTION,
            reasoning={"effort": "low"},
            max_output_tokens=1024,
            store=False,
        )
        if response.status != "completed" or not response.output_text.strip():
            raise SystemExit(f"No complete text answer for {name}.")
        answers[name] = response.output_text.strip()
    return answers


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--live", action="store_true", help="Send four paid Responses API requests."
    )
    if not parser.parse_args().live:
        print(
            json.dumps(
                {"input": QUESTION, "shared": COMMON, "styles": STYLES}, indent=2
            )
        )
        return
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        parser.error("Set OPENAI_API_KEY before using --live.")
    try:
        with OpenAI(max_retries=0, timeout=60) as client:
            answers = compare(client)
    except OpenAIError:
        raise SystemExit(
            "API request failed. Check credentials, model access and connectivity."
        ) from None
    print(json.dumps(answers, indent=2))


if __name__ == "__main__":
    main()
