"""Malformed addresses in the environment: a proxy or a Claude API base URL written wrongly."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import os
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_anthropic_provider as base
from ai_translator.config import Model
from ai_translator.provider import BAD_PROXY, OpenAIAPI, ProviderError

AnthropicAPI = base.AnthropicAPI
PROXY_NAMES = ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy",
               "NO_PROXY", "no_proxy")


class Environment(TestCase):
    def environment(self, values: dict) -> None:
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        patcher = patch.dict(os.environ, {"HOME": home.name, "XDG_CONFIG_HOME": home.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in PROXY_NAMES + ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_BASE_URL"):
            os.environ.pop(name, None)
        os.environ.update(values)


class OpenAIProxyAddressTests(Environment):
    def test_a_malformed_proxy_is_refused_before_a_request_is_counted(self):
        # A made-up key; urllib refuses the address before any connection is made.
        proxy = "http:/user:s3cret@127.0.0.1:9"
        self.environment({"OPENAI_API_KEY": "sk-local-test", "HTTPS_PROXY": proxy, "https_proxy": proxy})
        with self.assertRaises(ProviderError) as caught:
            OpenAIAPI(10).check()
        self.assertEqual(str(caught.exception), BAD_PROXY)
        with self.assertRaises(ProviderError) as caught:
            OpenAIAPI(10).complete(Model("gpt-5.5", ""), "I", "{}", base.SCHEMA)
        self.assertEqual(str(caught.exception), BAD_PROXY)
        self.assertNotIn("s3cret", str(caught.exception))

    def test_a_proxy_that_is_bypassed_is_not_checked(self):
        proxy = "http:/user:s3cret@127.0.0.1:9"
        self.environment({"OPENAI_API_KEY": "sk-local-test", "https_proxy": proxy, "no_proxy": "api.openai.com"})
        OpenAIAPI(10).check()


@skipIf(AnthropicAPI is None, "Нужно дополнение anthropic")
class AnthropicAddressTests(Environment):
    def test_a_malformed_base_url_is_named(self):
        from ai_translator.anthropic_provider import BAD_ADDRESS

        for address in ("http://[::1", "http://127.0.0.1:abc"):
            with self.subTest(address=address):
                self.environment({"ANTHROPIC_API_KEY": "local-test-key", "ANTHROPIC_BASE_URL": address})
                with self.assertRaises(ProviderError) as caught:
                    AnthropicAPI(10)
                self.assertEqual(str(caught.exception), BAD_ADDRESS)

    def test_a_malformed_proxy_is_named_without_its_password(self):
        from ai_translator.anthropic_provider import BAD_ADDRESS

        proxy = "socks9://user:s3cret@127.0.0.1:9"
        self.environment({"ANTHROPIC_API_KEY": "local-test-key", "HTTPS_PROXY": proxy, "https_proxy": proxy,
                          "ANTHROPIC_BASE_URL": "https://claude-api.invalid"})
        with self.assertRaises(ProviderError) as caught:
            AnthropicAPI(10)
        self.assertEqual(str(caught.exception), BAD_ADDRESS)
