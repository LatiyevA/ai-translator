"""Round 23: profile checks under --provider and the Claude API sign-in check, keys and broken streams."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import os
import socket
import threading
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator.config import ModelSettingError, parse_config
from ai_translator.provider import CANCELLED, AuthenticationError, ProviderCancelled, ProviderError

try:
    import anthropic  # noqa: F401
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_ANTHROPIC") == "1":
        raise
    AnthropicAPI = None
else:
    from ai_translator.anthropic_provider import AnthropicAPI
    from test_anthropic_provider import MODEL, SCHEMA, LocalMessagesAPI, message_stream, streamed


class ForeignProfileTests(TestCase):
    def test_a_profile_of_another_provider_is_still_checked(self):
        broken = {
            "provider name": 'provider = "codx"\n',
            "stage key": 'provider = "codex"\n[translate]\nmodle = "x"\n',
            "stage table": 'provider = "codex"\ntranslate = "x"\n',
            "reasoning type": 'provider = "codex"\n[edit]\nreasoning = 3\n',
            "reasoning value": 'provider = "codex"\n[edit]\nreasoning = "very high"\n',
            "model name": 'provider = "codex"\n[review]\nmodel = "-x"\n',
        }
        for case, content in broken.items():
            for override in (None, "claude-code"):
                with self.subTest(case=case, override=override), self.assertRaises(ValueError):
                    parse_config(content, override)

    def test_the_override_still_uses_its_own_defaults(self):
        settings = parse_config('provider = "codex"\n[translate]\nmodel = "gpt-x"\n', "claude-code")
        self.assertEqual(settings.models["translate"].name, "sonnet")

    def test_a_profile_without_a_provider_line_keeps_its_settings(self):
        settings = parse_config('[translate]\nreasoning = "high"\n', "claude-code")
        self.assertEqual((settings.models["translate"].name, settings.models["translate"].reasoning),
                         ("sonnet", "high"))
        self.assertEqual(settings.models["glossary"].name, "haiku")

    def test_the_error_names_the_stage(self):
        with self.assertRaises(ModelSettingError) as caught:
            parse_config('provider = "codex"\n[edit]\nreasoning = "very high"\n', "anthropic-api")
        self.assertEqual((caught.exception.stage, caught.exception.field), ("edit", "reasoning"))


@skipIf(AnthropicAPI is None, "Нужно дополнение anthropic")
class ClaudeAPITests(TestCase):
    def setUp(self):
        home = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"ANTHROPIC_API_KEY": "local-test-key", "HOME": home,
                                                  "XDG_CONFIG_HOME": home}))
        for name in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
            os.environ.pop(name, None)
        self.addCleanup(CANCELLED.clear)

    def silent_server(self) -> str:
        """A server that accepts the connection and never answers."""
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen()
        held = []
        threading.Thread(target=lambda: held.append(server.accept()), daemon=True).start()
        self.addCleanup(lambda: [connection.close() for connection, _ in held])
        self.addCleanup(server.close)
        return f"http://127.0.0.1:{server.getsockname()[1]}"

    def test_a_stop_request_ends_the_sign_in_check(self):
        os.environ["ANTHROPIC_BASE_URL"] = self.silent_server()
        backend = AnthropicAPI(30)
        threading.Timer(0.3, CANCELLED.set).start()
        started = monotonic()
        with self.assertRaises(ProviderCancelled):
            backend.check()
        self.assertLess(monotonic() - started, 3)

    def test_the_sign_in_check_gives_up_on_a_silent_server(self):
        os.environ["ANTHROPIC_BASE_URL"] = self.silent_server()
        backend = AnthropicAPI(1)
        started = monotonic()
        with self.assertRaises(ProviderError) as caught:
            backend.check()
        self.assertLess(monotonic() - started, 5)
        self.assertIn("не ответил за 1 с", str(caught.exception))

    def test_the_sign_in_check_is_capped_below_the_request_timeout(self):
        api = self.enterContext(LocalMessagesAPI())
        os.environ["ANTHROPIC_BASE_URL"] = api.url
        backend = AnthropicAPI(600)
        seen = []
        original = backend.client.with_options

        def record(**options):
            seen.append(options.get("timeout"))
            return original(**options)

        with patch.object(backend.client, "with_options", side_effect=record):
            backend.check()
        self.assertEqual(seen, [20.0])

    def test_a_key_with_a_stray_character_is_named_without_echoing_it(self):
        api = self.enterContext(LocalMessagesAPI())
        os.environ["ANTHROPIC_BASE_URL"] = api.url
        for key in ("local-test-key\r\nX-Injected: 1", "local-тест-key", "local test key"):
            os.environ["ANTHROPIC_API_KEY"] = key
            with self.subTest(key=key), self.assertRaises(AuthenticationError) as caught:
                AnthropicAPI(5)
            self.assertIn("ANTHROPIC_API_KEY содержит недопустимые символы", str(caught.exception))
            self.assertNotIn("local", str(caught.exception))
        self.assertEqual(api.requests, [])

    def test_spaces_around_a_key_are_trimmed(self):
        api = self.enterContext(LocalMessagesAPI())
        os.environ["ANTHROPIC_BASE_URL"] = api.url
        os.environ["ANTHROPIC_API_KEY"] = "  local-test-key\n"
        api.script.append(streamed('{"result": "да"}'))
        self.assertEqual(AnthropicAPI(5).complete(MODEL, "I", "{}", SCHEMA), {"result": "да"})
        headers = api.requests[-1]["headers"]
        sent = headers.get("x-api-key") or headers.get("authorization", "").removeprefix("Bearer ")
        self.assertEqual(sent, "local-test-key")

    def test_an_error_inside_an_open_stream_is_reported_plainly(self):
        api = self.enterContext(LocalMessagesAPI())
        os.environ["ANTHROPIC_BASE_URL"] = api.url
        api.script.append((200, {"content-type": "text/event-stream"}, message_stream("", cut_after_start=True)))
        with self.assertRaises(ProviderError) as caught:
            AnthropicAPI(30).complete(MODEL, "I", "{}", SCHEMA)
        message = str(caught.exception)
        self.assertIn("Claude API прервал ответ: сервер перегружен", message)
        self.assertNotIn("HTTP 200", message)
        self.assertNotIsInstance(caught.exception, AuthenticationError)
        self.assertEqual(len(api.requests), 1)
