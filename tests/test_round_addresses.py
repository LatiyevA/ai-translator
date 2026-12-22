"""Malformed addresses in the environment: a proxy or a Claude API base URL written wrongly."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import json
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


@skipIf(AnthropicAPI is None, "Нужно дополнение anthropic")
class AnthropicOutputCapTests(TestCase):
    setUp = base.AnthropicProviderTests.setUp

    def test_a_model_with_a_lower_output_cap_is_asked_again_under_it(self):

        message = ("max_tokens: 64000 > 32000, which is the maximum allowed number of output tokens "
                   "for claude-opus-4-1-20250805")
        payload = json.dumps({"type": "error", "error": {"type": "invalid_request_error", "message": message}})
        self.api.script += [(400, {"content-type": "application/json"}, payload.encode()),
                            base.streamed('{"result": "раз"}'), base.streamed('{"result": "два"}')]
        backend = AnthropicAPI(30)
        model = Model("claude-opus-4-1", "")
        self.assertEqual(backend.complete(model, "I", "{}", base.SCHEMA), {"result": "раз"})
        self.assertEqual(backend.complete(model, "I", "{}", base.SCHEMA), {"result": "два"})
        self.assertEqual([r["body"]["max_tokens"] for r in self.api.requests], [64000, 32000, 32000])

    def test_a_cap_that_does_not_lower_the_limit_is_reported(self):

        message = "max_tokens: 64000 > 64000, which is the maximum allowed number of output tokens"
        payload = json.dumps({"type": "error", "error": {"type": "invalid_request_error", "message": message}})
        self.api.script.append((400, {"content-type": "application/json"}, payload.encode()))
        with self.assertRaises(ProviderError):
            AnthropicAPI(30).complete(Model("claude-x", ""), "I", "{}", base.SCHEMA)
        self.assertEqual(len(self.api.requests), 1)
