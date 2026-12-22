"""Round 11: provider failures that cannot recover end at once, and the sign-in check is retried and shared."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import json
import os
import sqlite3
import threading
import time
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.config import parse_config
from ai_translator.provider import AnswerTooLong, AuthenticationError, ProviderError, TransientProviderError
from test_anthropic_provider import MODEL, SCHEMA, AnthropicAPI, LocalMessagesAPI, streamed


@skipIf(AnthropicAPI is None, "Нужно дополнение anthropic")
class ClaudeLimitTests(TestCase):
    def setUp(self):
        self.api = LocalMessagesAPI().__enter__()
        self.addCleanup(self.api.__exit__)
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        environment = patch.dict(os.environ, {
            "ANTHROPIC_BASE_URL": self.api.url, "ANTHROPIC_API_KEY": "local-test-key",
            "HOME": home.name, "XDG_CONFIG_HOME": home.name,
        })
        environment.start()
        self.addCleanup(environment.stop)

    def test_a_spend_limit_is_final_and_says_what_to_do(self):
        body = {"type": "error", "error": {"type": "rate_limit_error", "message": "Your workspace reached its spend limit.",
                                           "details": {"error_code": "enforced_spend_limit_reached"}}}
        self.api.script.append((429, {"content-type": "application/json"}, json.dumps(body).encode()))
        with self.assertRaises(ProviderError) as failure:
            AnthropicAPI(30).complete(MODEL, "I", "{}", SCHEMA)
        self.assertIs(type(failure.exception), ProviderError)
        self.assertIn("лимит расходов", str(failure.exception))

    def test_an_answer_cut_by_the_context_window_is_not_sent_for_a_correction(self):
        self.api.script.append(streamed('{"result": "обре', stop_reason="model_context_window_exceeded"))
        with self.assertRaises(ProviderError) as failure:
            AnthropicAPI(30).complete(MODEL, "I", "{}", SCHEMA)
        self.assertIs(type(failure.exception), AnswerTooLong)
        self.assertIn("batch_chars", str(failure.exception))


class FakeBackend:
    def __init__(self, failures, pause=0.0):
        self.failures = failures
        self.pause = pause
        self.checks = 0
        self.sent = 0

    def check(self):
        self.checks += 1
        time.sleep(self.pause)
        if self.failures:
            raise self.failures.pop(0)

    def complete(self, model, instructions, data, schema):
        self.sent += 1
        return {"ok": True}


class SignInTests(TestCase):
    def requests(self, backend, **options):
        connection = sqlite3.connect(":memory:", check_same_thread=False)
        self.addCleanup(connection.close)
        patcher = patch.object(pipeline, "provider_backend", lambda provider, timeout: backend)
        patcher.start()
        self.addCleanup(patcher.stop)
        return pipeline.Requests(connection, parse_config('provider = "anthropic-api"'), **options)

    def test_an_overloaded_sign_in_check_is_retried_without_spending_attempts(self):
        backend = FakeBackend([TransientProviderError("HTTP 529", 9.0), TransientProviderError("HTTP 529")])
        pauses, retries = [], []
        requests = self.requests(backend, sleep=pauses.append, max_calls=1,
                                 on_retry=lambda stage, number, delay, exc: retries.append((stage, number)))
        self.assertEqual(requests.run("translate", "x", {"blocks": []}, {"type": "object"}, lambda value: value),
                         {"ok": True})
        self.assertEqual((backend.checks, backend.sent, requests.calls), (3, 1, 1))
        self.assertEqual(pauses, [9.0, 20.0])
        self.assertEqual(retries, [("translate", 1), ("translate", 2)])

    def test_a_refused_sign_in_is_checked_once_for_all_parallel_lanes(self):
        backend = FakeBackend([AuthenticationError("Нужен вход.")] * 4, pause=0.2)
        requests = self.requests(backend, sleep=lambda delay: None)
        errors = []

        def lane(number):
            try:
                requests.run("translate", f"x{number}", {"blocks": [number]}, {"type": "object"}, lambda value: value)
            except AuthenticationError as exc:
                errors.append(str(exc))

        lanes = [threading.Thread(target=lane, args=(number,)) for number in range(4)]
        for thread in lanes:
            thread.start()
        for thread in lanes:
            thread.join(10)
        self.assertEqual(errors, ["Нужен вход."] * 4)
        self.assertEqual((backend.checks, backend.sent, requests.calls), (1, 0, 0))
