"""Round 25: Codex sign-in and error events, OpenAI API network and failed answers."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import socket
import ssl
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.error import URLError

from ai_translator.config import Model
from ai_translator.provider import AuthenticationError, Codex, OpenAIAPI, ProviderError

SCHEMA = {"type": "object"}
MODEL = Model("test-model", "low")


def codex_output(events, returncode=0, stderr=""):
    stdout = "\n".join(event if isinstance(event, str) else json.dumps(event) for event in events)
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


class CodexTests(TestCase):
    def complete(self, result):
        home = self.enterContext(TemporaryDirectory())
        with patch.dict("os.environ", {"CODEX_HOME": home}), \
                patch("ai_translator.provider.shutil.which", return_value="/fake/codex"), \
                patch("ai_translator.provider._run_cli", return_value=result):
            return Codex(3).complete(MODEL, "instructions", "{}", SCHEMA)

    def test_an_expired_sign_in_asks_to_sign_in_again(self):
        message = ("unexpected status 401 Unauthorized: Your refresh token has expired. "
                   "Please log out and sign in again.")
        result = codex_output([{"type": "turn.started"}, {"type": "error", "message": message},
                               {"type": "turn.failed", "error": {"message": message}}], returncode=1)
        with self.assertRaises(AuthenticationError) as caught:
            self.complete(result)
        self.assertIn("codex login", str(caught.exception))

    def test_a_top_level_error_event_names_the_cause(self):
        result = codex_output([{"type": "error", "message": "You've hit your usage limit. Try again later."}],
                              returncode=1, stderr="ERROR: something else\n")
        with self.assertRaisesRegex(ProviderError, "Достигнут лимит Codex"):
            self.complete(result)

    def test_an_upper_case_error_line_in_stderr_is_read(self):
        with self.assertRaisesRegex(ProviderError, "Достигнут лимит Codex"):
            self.complete(codex_output([], returncode=1, stderr="ERROR: You've hit your usage limit.\n"))

    def test_a_damaged_line_after_the_finished_turn_keeps_the_answer(self):
        events = [{"type": "turn.started"},
                  {"type": "item.completed", "item": {"type": "agent_message", "text": '{"a": 1}'}},
                  {"type": "turn.completed"}, '{"type": "item.completed", "text": "\udcff"}']
        self.assertEqual(self.complete(codex_output(events)), {"a": 1})

    def test_a_damaged_line_inside_the_turn_still_fails(self):
        events = [{"type": "turn.started"}, '{"type": "item.completed", "text": "\udcff"}',
                  {"type": "item.completed", "item": {"type": "agent_message", "text": '{"a": 1}'}},
                  {"type": "turn.completed"}]
        with self.assertRaisesRegex(ProviderError, "повреждённый UTF-8"):
            self.complete(codex_output(events))


class OpenAITests(TestCase):
    def failure(self, **patched):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}), \
                patch("ai_translator.provider._api_open", **patched), self.assertRaises(ProviderError) as caught:
            OpenAIAPI(3).complete(MODEL, "instructions", "{}", SCHEMA)
        return str(caught.exception)

    def test_a_network_failure_is_worded_plainly(self):
        for reason in (socket.gaierror(-2, "Name or service not known"), ConnectionRefusedError(111, "refused")):
            with self.subTest(reason=reason):
                message = self.failure(side_effect=URLError(reason))
                self.assertEqual(message, "OpenAI API недоступен. Проверьте подключение к сети или прокси.")

    def test_a_certificate_failure_points_to_the_proxy_certificate(self):
        message = self.failure(side_effect=URLError(ssl.SSLCertVerificationError(1, "certificate verify failed")))
        self.assertIn("SSL_CERT_FILE", message)
        self.assertIn("certificate verify failed", message)

    def test_a_failed_answer_keeps_its_cause(self):
        body = {"status": "failed", "error": {"code": "server_error", "message": "The server had an error test-key"},
                "output": []}
        message = self.failure(return_value=io.BytesIO(json.dumps(body).encode()))
        self.assertEqual(message, "OpenAI API не завершил ответ: The server had an error [скрыто].")
