import unittest

from examples.api_request_parallel_processor import api_endpoint_from_url


class TestApiEndpointFromUrl(unittest.TestCase):
    def test_versioned_urls_use_only_the_path(self):
        for url, endpoint in (
            ("https://api.openai.com/v1/embeddings", "embeddings"),
            ("https://gateway.example/v1/embeddings?route=primary", "embeddings"),
            ("https://gateway.example/v1/chat/completions?route=primary", "chat/completions"),
            ("https://gateway.example/v1/completions#example", "completions"),
        ):
            with self.subTest(url=url):
                self.assertEqual(api_endpoint_from_url(url), endpoint)

    def test_azure_deployment_url_keeps_its_endpoint(self):
        url = (
            "https://example.openai.azure.com/openai/deployments/my-deployment/"
            "embeddings?api-version=2024-10-21"
        )

        self.assertEqual(api_endpoint_from_url(url), "embeddings")
