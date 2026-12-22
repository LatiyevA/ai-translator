"""Round 157: doctor can check every provider at once."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.config import DEFAULT_MODELS
from ai_translator.provider import AuthenticationError, ProviderError


class DoctorTests(TestCase):
    def run_doctor(self, *ready):
        def backend(name, timeout):
            if name == "codex":
                raise ProviderError("Установите Codex CLI.")

            class Backend:
                def check(self):
                    if name == "antigravity":
                        return name in ready
                    if name not in ready:
                        raise AuthenticationError("Нужен вход.")
            return Backend()

        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", backend), redirect_stdout(output), redirect_stderr(io.StringIO()):
            code = cli(["doctor", "--provider", "all", "--json-events"]) or 0
        return code, [json.loads(line) for line in output.getvalue().splitlines()]

    def test_every_provider_is_named_with_its_advice(self):
        code, events = self.run_doctor("claude-code")
        self.assertEqual(code, 0)
        self.assertEqual([event["provider"] for event in events], list(DEFAULT_MODELS))
        self.assertEqual([event["provider"] for event in events if event["ready"]], ["claude-code"])
        self.assertIn("Установите Codex CLI.", events[0]["message"])

    def test_no_provider_at_all_is_an_error(self):
        code, events = self.run_doctor()
        self.assertEqual((code, events[-1]["event"]), (1, "error"))
