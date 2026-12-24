"""Exercise the real Harmony renderer with the official vocabulary."""

import json
import re
import unittest
from pathlib import Path

from openai_harmony import (
    Conversation,
    HarmonyEncodingName,
    Message,
    Role,
    StreamableParser,
    load_harmony_encoding,
)

from weather import (
    RECIPIENT,
    completion_tokens,
    parse_completion,
    run_example,
    weather_prompt,
)

ARTICLE = Path(__file__).resolve().parents[2] / "articles" / "openai-harmony.md"


class WeatherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.encoding = load_harmony_encoding(HarmonyEncodingName.HARMONY_GPT_OSS)

    def test_complete_exchange_returns_only_the_final_text(self):
        self.assertEqual(
            run_example(self.encoding),
            "The temperature in Tokyo is 20 degrees Celsius.",
        )

    def test_prompt_includes_function_and_assistant_prefix(self):
        prompt = self.encoding.render_conversation_for_completion(
            Conversation.from_messages(weather_prompt()), Role.ASSISTANT
        )
        text = self.encoding.decode(prompt)
        self.assertIn("type get_current_weather", text)
        self.assertTrue(text.endswith("<|end|><|start|>assistant"))

    def test_unicode_reply_excludes_prompt_and_keeps_return(self):
        answer = Message.from_role_and_content(
            Role.ASSISTANT, "東京 20 °C"
        ).with_channel("final")
        tokens = completion_tokens(self.encoding, weather_prompt(), answer)
        self.assertEqual(
            self.encoding.decode(tokens),
            "<|channel|>final<|message|>東京 20 °C<|return|>",
        )
        self.assertEqual(parse_completion(self.encoding, tokens), answer)

    def test_confirmed_end_after_the_engine_strips_the_stop_token(self):
        answer = Message.from_role_and_content(Role.ASSISTANT, "Tokyo").with_channel(
            "final"
        )
        tokens = completion_tokens(self.encoding, weather_prompt(), answer)
        stream = StreamableParser(self.encoding, role=Role.ASSISTANT)
        for token in tokens[:-1]:
            stream.process(token)
        self.assertEqual(stream.messages, [])
        stream.process_eos()
        self.assertEqual(stream.messages, [answer])

    def test_truncated_or_wrong_stop(self):
        # Special tokens are allowed only for these fixed test strings.
        for suffix in ("", "<|end|>", "<|call|>"):
            with self.subTest(suffix=suffix):
                tokens = self.encoding.encode(
                    "<|channel|>final<|message|>Tokyo" + suffix, allowed_special="all"
                )
                with self.assertRaisesRegex(ValueError, "stop token"):
                    parse_completion(self.encoding, tokens)

    def test_call_must_not_end_with_return(self):
        tokens = self.encoding.encode(
            "<|channel|>commentary to=functions.get_current_weather<|constrain|>json"
            '<|message|>{"location":"Tokyo"}<|return|>',
            allowed_special="all",
        )
        with self.assertRaisesRegex(ValueError, "stop token"):
            parse_completion(self.encoding, tokens)

    def test_article_token_ids(self):
        article = ARTICLE.read_text(encoding="utf-8")
        rows = re.findall(r"^\| <&#124;(\w+)&#124;> .*?`(\d+)` \|$", article, re.M)
        self.assertEqual(len(rows), 7)
        self.assertEqual(
            {label for label, _ in rows},
            {"start", "end", "message", "channel", "constrain", "return", "call"},
        )
        for label, token in rows:
            with self.subTest(label=label):
                self.assertEqual(self.encoding.decode([int(token)]), f"<|{label}|>")

    def test_article_tool_call_includes_two_distinct_messages(self):
        # The longer guide also illustrates an intermediate message before the action.
        article = ARTICLE.read_text(encoding="utf-8")
        section = article.split("#### Receiving tool calls\n", 1)[1].split(
            "#### Handling tool calls", 1
        )[0]
        example = section.split("```\n", 1)[1].split("\n```", 1)[0]
        tokens = self.encoding.encode(example, allowed_special="all")
        self.assertEqual(self.encoding.decode(tokens[-1:]), "<|call|>")
        first, call = self.encoding.parse_messages_from_completion_tokens(
            tokens, role=Role.ASSISTANT
        )
        self.assertEqual(first.channel, "analysis")
        self.assertEqual(call.channel, "commentary")
        self.assertEqual(call.recipient, RECIPIENT)
        self.assertEqual(call.content_type, "<|constrain|>json")
        self.assertEqual(
            json.loads(call.content[0].text), {"location": "San Francisco"}
        )
        stream = StreamableParser(self.encoding, role=Role.ASSISTANT)
        for token in tokens:
            stream.process(token)
        self.assertEqual(stream.messages, [first, call])
