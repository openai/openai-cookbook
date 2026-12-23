"""Offline tests for the parallel request processor's token estimates."""

import unittest
from unittest.mock import patch

import tiktoken
from api_request_parallel_processor import num_tokens_consumed_from_request


class CompletionBudgetTests(unittest.TestCase):
    def setUp(self):
        encoding = tiktoken.Encoding(
            name="test-bytes",
            pat_str=r"(?s).",
            mergeable_ranks={bytes([byte]): byte for byte in range(256)},
            special_tokens={},
        )
        encoder_patch = patch.object(tiktoken, "get_encoding", return_value=encoding)
        encoder_patch.start()
        self.addCleanup(encoder_patch.stop)

    def test_chat_completion_budget(self):
        messages = [{"role": "user", "content": "hello"}]
        cases = [
            ({"max_completion_tokens": 500}, 515),
            ({"max_completion_tokens": 500, "n": 2}, 1015),
            ({"max_completion_tokens": 500, "max_tokens": 30}, 515),
            ({"max_tokens": 30}, 45),
            ({"max_completion_tokens": None, "max_tokens": 30}, 45),
            ({"max_completion_tokens": None, "max_tokens": None}, 30),
            ({}, 30),
        ]
        for options, expected in cases:
            with self.subTest(options=options):
                request = {"messages": messages, **options}
                self.assertEqual(
                    num_tokens_consumed_from_request(
                        request, "chat/completions", "test-bytes"
                    ),
                    expected,
                )

    def test_legacy_completion_budget_for_multiple_prompts(self):
        request = {"prompt": ["hello", "world"], "max_tokens": 30, "n": 2}
        self.assertEqual(
            num_tokens_consumed_from_request(request, "completions", "test-bytes"), 130
        )

    def test_embedding_token_count(self):
        request = {"input": ["hello", "world"]}
        self.assertEqual(
            num_tokens_consumed_from_request(request, "embeddings", "test-bytes"), 10
        )
