"""Render a gpt-oss weather exchange and parse each assistant completion twice."""

from openai_harmony import (
    Author,
    Conversation,
    DeveloperContent,
    HarmonyEncoding,
    HarmonyEncodingName,
    HarmonyError,
    Message,
    RenderConversationConfig,
    Role,
    StreamableParser,
    SystemContent,
    ToolDescription,
    load_harmony_encoding,
)

FUNCTION = "get_current_weather"
RECIPIENT = f"functions.{FUNCTION}"


def weather_prompt() -> list[Message]:
    tool = ToolDescription.new(
        FUNCTION,
        "Look up the temperature in degrees Celsius.",
        parameters={
            "type": "object",
            "properties": {"location": {"type": "string", "enum": ["Tokyo"]}},
            "required": ["location"],
            "additionalProperties": False,
        },
    )
    developer = (
        DeveloperContent.new()
        .with_instructions("Use the weather tool and report temperatures in Celsius.")
        .with_function_tools([tool])
    )
    return [
        Message.from_role_and_content(Role.SYSTEM, SystemContent.new()),
        Message.from_role_and_content(Role.DEVELOPER, developer),
        Message.from_role_and_content(Role.USER, "What is the temperature in Tokyo?"),
    ]


def completion_tokens(
    encoding: HarmonyEncoding, history: list[Message], reply: Message
) -> list[int]:
    """Render a known reply with cleaned history and the active turn intact."""
    # Adding a final answer can trigger automatic filtering on only the training
    # side. Both renders must see the same messages up to the assistant prefix.
    config = RenderConversationConfig(auto_drop_analysis=False)
    prompt = encoding.render_conversation_for_completion(
        Conversation.from_messages(history), Role.ASSISTANT, config=config
    )
    complete = encoding.render_conversation_for_training(
        Conversation.from_messages([*history, reply]), config=config
    )
    # The prompt already ends with the assistant role. Don't parse that prefix again.
    if complete[: len(prompt)] != prompt:
        raise ValueError("The example completion does not extend the prompt.")
    return complete[len(prompt) :]


def parse_completion(encoding: HarmonyEncoding, tokens: list[int]) -> Message:
    """Compare batch and streaming parsing for one complete example message."""
    if not tokens or tokens[-1] not in encoding.stop_tokens_for_assistant_actions():
        raise ValueError(
            "Expected a complete assistant action including its stop token."
        )

    messages = encoding.parse_messages_from_completion_tokens(
        tokens, role=Role.ASSISTANT
    )
    stream = StreamableParser(encoding, role=Role.ASSISTANT)
    for token in tokens:
        stream.process(token)
    if stream.messages != messages or len(messages) != 1:
        raise ValueError("Expected both parsers to find the same single message.")
    message = messages[0]
    # The parser accepts either stop token. Check which action actually ended.
    stop = encoding.decode([tokens[-1]])
    if stop == "<|call|>" and message.channel == "commentary" and message.recipient:
        return message
    if (
        stop == "<|return|>"
        and message.channel == "final"
        and message.recipient is None
    ):
        return message
    raise ValueError("The stop token does not match the expected action.")


def completed_turn_history(turn: list[Message]) -> list[Message]:
    """Keep an active tool exchange intact until the assistant finishes the turn."""
    if (
        not turn
        or turn[-1].author.role != Role.ASSISTANT
        or turn[-1].channel != "final"
        or turn[-1].recipient is not None
    ):
        raise ValueError("Wait for the final answer before saving this turn.")
    return [message for message in turn if message.channel != "analysis"]


def run_example(encoding: HarmonyEncoding) -> str:
    history = weather_prompt()

    # Both assistant replies are fixed examples. No weather service is involved.
    request = (
        Message.from_role_and_content(Role.ASSISTANT, '{"location":"Tokyo"}')
        .with_channel("commentary")
        .with_recipient(RECIPIENT)
        .with_content_type("<|constrain|>json")
    )
    call = parse_completion(encoding, completion_tokens(encoding, history, request))
    if call != request:
        raise ValueError("Unexpected function call or arguments.")
    history.append(call)

    result = (
        Message.from_author_and_content(
            Author.new(Role.TOOL, RECIPIENT), '{"celsius":20}'
        )
        .with_recipient("assistant")
        .with_channel("commentary")
    )
    history.append(result)

    reply = Message.from_role_and_content(
        Role.ASSISTANT, "The temperature in Tokyo is 20 degrees Celsius."
    ).with_channel("final")
    answer = parse_completion(encoding, completion_tokens(encoding, history, reply))
    if answer != reply:
        raise ValueError("Unexpected final reply.")
    return answer.content[0].text


if __name__ == "__main__":
    try:
        encoding = load_harmony_encoding(HarmonyEncodingName.HARMONY_GPT_OSS)
    except HarmonyError as exc:
        raise SystemExit(
            "Could not load the Harmony vocabulary. Check network access or set "
            "TIKTOKEN_ENCODINGS_BASE to the directory containing o200k_base.tiktoken."
        ) from exc
    print(run_example(encoding))
