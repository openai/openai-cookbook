from openai.types.responses import Response


def completed_text(response: Response) -> str:
    """Only use a finished answer. Never treat a refusal or a partial result as output."""
    if response.status != "completed":
        raise ValueError("The response did not complete.")
    for item in response.output:
        if item.type == "message" and any(part.type == "refusal" for part in item.content):
            raise ValueError("The model refused the request.")
    if not response.output_text.strip():
        raise ValueError("The response had no text.")
    return response.output_text
