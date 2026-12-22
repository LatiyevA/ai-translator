"""Round 141: a lost network or an overloaded service pauses a subscription CLI instead of ending the run."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import sqlite3
from contextlib import closing
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from test_round_cli_providers import MODEL, SCHEMA, codex_output

from ai_translator import pipeline
from ai_translator.config import parse_config
from ai_translator.provider import (
    Antigravity, AuthenticationError, ClaudeCode, Codex, ProviderError, TransientProviderError, UsageLimit,
)

NETWORK = ("API Error: Unable to connect to API (ECONNRESET)", "TypeError: fetch failed",
           "stream disconnected before completion: error sending request for url", "getaddrinfo ENOTFOUND host",
           "Connection error.", "dial tcp: lookup host: no such host")
OVERLOAD = ('API Error: 529 {"type":"error","error":{"type":"overloaded_error"}}', "API Error: 500 Internal server error",
            "unexpected status 503 Service Unavailable", "Selected model is at capacity. Please try a different model.",
            "UNAVAILABLE: the model is overloaded.")
FINAL = ("something else", "Processed 503 characters", "API Error: 400 invalid request")


def failures(words):
    """The same words as each subscription CLI passes them on."""
    yield codex_output([{"type": "turn.started"}, {"type": "turn.failed", "error": {"message": words}}], 1), Codex
    yield codex_output([{"type": "result", "subtype": "success", "is_error": True, "result": words}], 1), ClaudeCode
    yield codex_output([{"event": "result", "result": {"status": "ERROR", "error": words}}], 1), Antigravity


class CliTransientTests(TestCase):
    def failure(self, provider, result):
        home = self.enterContext(TemporaryDirectory())
        with patch.dict("os.environ", {"CODEX_HOME": home}), \
                patch("ai_translator.provider.shutil.which", return_value="/fake/cli"), \
                patch("ai_translator.provider._run_cli", return_value=result), \
                self.assertRaises(ProviderError) as caught:
            provider(3).complete(MODEL, "instructions", "{}", SCHEMA)
        return caught.exception

    def test_passing_trouble_can_be_retried(self):
        for group, said in ((NETWORK, "связь"), (OVERLOAD, "перегружен")):
            for words in group:
                for result, provider in failures(words):
                    with self.subTest(words=words, provider=provider.__name__):
                        error = self.failure(provider, result)
                        self.assertIsInstance(error, TransientProviderError)
                        self.assertIn(said, str(error))

    def test_other_failures_stay_final(self):
        for words in FINAL:
            for result, provider in failures(words):
                with self.subTest(words=words, provider=provider.__name__):
                    self.assertNotIsInstance(self.failure(provider, result), TransientProviderError)

    def test_a_spent_limit_and_a_lost_sign_in_come_before_the_network(self):
        for words, kind in (("Connection error. You've hit your usage limit.", UsageLimit),
                            ("status 401 Unauthorized, connection closed", AuthenticationError)):
            for result, provider in failures(words):
                with self.subTest(words=words, provider=provider.__name__):
                    self.assertIsInstance(self.failure(provider, result), kind)

    def test_an_unattended_run_outlasts_a_longer_outage(self):
        class Down:
            sent = 0

            def check(self):
                pass

            def complete(self, *_):
                self.sent += 1
                raise TransientProviderError("Нет связи.", 1500.0 if self.sent == 1 else None)

        for on_limit, sent, pauses in ((None, 1, []), (lambda *_: None, 9, [1500, 20, 60, 300, 900, 1800, 1800, 1800])):
            with self.subTest(waits=on_limit is not None), closing(sqlite3.connect(":memory:")) as db:
                backend, slept = Down(), []
                with patch.object(pipeline, "provider_backend", lambda *_: backend):
                    requests = pipeline.Requests(db, parse_config('provider = "codex"'), sleep=slept.append, on_limit=on_limit)
                    with self.assertRaises(ProviderError):
                        requests.run("translate", "task", {"text": "字"}, SCHEMA, lambda answer: answer)
                self.assertEqual((backend.sent, slept), (sent, pauses))

    def test_the_run_goes_on_after_the_network_returns(self):
        answer = {"type": "result", "subtype": "success", "is_error": False, "structured_output": {"a": 1}}
        results = [codex_output([{"type": "result", "is_error": True, "result": NETWORK[0]}], 1),
                   codex_output([answer])]
        pauses = []
        with closing(sqlite3.connect(":memory:", check_same_thread=False)) as db, \
                patch("ai_translator.provider.shutil.which", return_value="/fake/cli"), \
                patch("ai_translator.provider._run_cli", side_effect=results), \
                patch.object(ClaudeCode, "check"):
            requests = pipeline.Requests(db, parse_config('provider = "claude-code"'), sleep=pauses.append)
            value = requests.run("translate", "task", {"text": "字"}, SCHEMA, lambda answer: answer)
        self.assertEqual((value, requests.calls), ({"a": 1}, 2))
        self.assertEqual(pauses, [5.0])
