"""Round 12: OpenAI cuts name their cause, Windows shims keep their environment, a stuck batch is named."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.config import Model
from ai_translator.prices import Tokens
from ai_translator.provider import AnswerTooLong, OpenAIAPI, ProviderError, ProviderRefusal, Usage, _cli_environment

MODEL = Model("gpt-6.2-sol", "low")
SCHEMA = {"type": "object", "properties": {"result": {"type": "string"}}, "required": ["result"],
          "additionalProperties": False}


class OpenAICutTests(TestCase):
    def answer(self, reason):
        body = {"status": "incomplete", "incomplete_details": {"reason": reason}, "output": []}
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}), patch(
            "ai_translator.provider._api_open", return_value=io.BytesIO(json.dumps(body).encode()),
        ), self.assertRaises(ProviderError) as failure:
            OpenAIAPI(3).complete(MODEL, "instructions", "{}", SCHEMA)
        return failure.exception

    def test_an_answer_cut_by_the_length_limit_suggests_smaller_batches(self):
        failure = self.answer("max_output_tokens")
        self.assertIs(type(failure), AnswerTooLong)
        self.assertIn("batch_chars", str(failure))

    def test_an_answer_cut_by_the_content_filter_is_a_refusal(self):
        self.assertIs(type(self.answer("content_filter")), ProviderRefusal)

    def test_an_unknown_cut_keeps_the_general_message(self):
        self.assertEqual(str(self.answer("other")), "OpenAI API вернул неполный ответ.")


class OpenAICacheTests(TestCase):
    def test_a_batch_is_not_written_to_the_cache_that_nothing_reads(self):
        answer = {"status": "completed", "usage": {"input_tokens": 9, "output_tokens": 3, "input_tokens_details": {"cached_tokens": 2, "cache_write_tokens": 4}},
                  "output": [{"type": "message", "status": "completed", "content": [{"type": "output_text", "text": '{"result": "да"}'}]}]}
        for name, sent in (("gpt-6.2-sol", True), ("gpt-6-luna", True), ("gpt-5.6-sol-2026-07-01", True), ("gpt-5.5", False), ("gpt-4o", False), ("o9", False)):
            with self.subTest(name), patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}), patch(
                    "ai_translator.provider._api_open", return_value=io.BytesIO(json.dumps(answer).encode())) as opened:
                backend = OpenAIAPI(3)
                self.assertEqual(backend.complete(Model(name, "low"), "instructions", "{}", SCHEMA), {"result": "да"})
                body = json.loads(opened.call_args[0][0].data)
                self.assertEqual(body.get("prompt_cache_options"), {"mode": "explicit"} if sent else None)
                self.assertEqual(backend.usage.by_model, {name: Tokens(9, 2, 4, 3, 1)})


class EnvironmentTests(TestCase):
    def test_windows_command_shims_keep_what_they_need_to_start_node(self):
        names = {"PATHEXT": ".COM;.EXE;.CMD", "COMSPEC": r"C:\Windows\system32\cmd.exe", "SYSTEMDRIVE": "C:",
                 "PROGRAMFILES": r"C:\Program Files", "OPENAI_API_KEY": "secret"}
        with patch.dict("os.environ", names):
            environment = _cli_environment()
        for name in ("PATHEXT", "COMSPEC", "SYSTEMDRIVE", "PROGRAMFILES"):
            self.assertEqual(environment.get(name), names[name])
        self.assertNotIn("OPENAI_API_KEY", environment)


class StuckBatch:
    def __init__(self, timeout):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        return {"translations": []}


class StuckBatchTests(TestCase):
    def test_a_batch_that_fails_twice_is_named_in_the_error(self):
        with TemporaryDirectory() as folder:
            book = Path(folder) / "book.txt"
            book.write_text("第一章\n她轻轻地推开门。\n\n第二章\n他慢慢地走进了房间里。\n", encoding="utf-8")
            stderr = io.StringIO()
            with patch.object(pipeline, "provider_backend", lambda name, timeout: StuckBatch(timeout)), redirect_stdout(io.StringIO()), \
                    redirect_stderr(stderr):
                status = cli(["translate", str(book), "--no-auto-glossary"])
        self.assertEqual(status, 1)
        self.assertIn("Число переводов", stderr.getvalue())
        self.assertRegex(stderr.getvalue(), r"Пакет 1 из \d+, начало: «")


class ModuleEntryTests(TestCase):
    def test_python_dash_m_runs_the_command_line(self):
        import subprocess
        import sys
        result = subprocess.run([sys.executable, "-m", "ai_translator", "--version"], capture_output=True, text=True,
                                timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.startswith("ai-translator "))
