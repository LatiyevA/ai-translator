"""CLI providers: a long stderr, damaged output on failure, a detached child, relative paths; quieter progress."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import os
import signal
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_provider_contracts as base
import test_translator
from ai_translator.cli import main as cli
from ai_translator.txt_reading import read_txt_document
from ai_translator.provider import AnswerTooLong, ClaudeCode, Codex, InvalidStructuredOutput, ProviderError

SUCCESS = json.dumps({"type": "result", "subtype": "success", "is_error": False, "structured_output": {"ok": True}})


class CliProviderTests(TestCase):
    python_provider = base.ProviderContracts.python_provider

    def test_a_long_stderr_keeps_the_answer(self):
        program = f"""
import sys
sys.stderr.buffer.write(b"warning " * 4000)
sys.stderr.buffer.flush()
sys.stdout.write({SUCCESS!r})
"""
        with self.python_provider(program), patch("ai_translator.provider._MAX_CLI_STDERR", 4096):
            self.assertEqual(ClaudeCode(5).complete(base.MODEL, "instructions", "{}", base.SCHEMA), {"ok": True})

    def test_damaged_output_of_a_failed_run_does_not_hide_its_reason(self):
        program = """
import sys
sys.stdout.buffer.write(b"\\xff\\xfe broken")
sys.stderr.write("API Error: 429 rate limit exceeded")
sys.exit(1)
"""
        with self.python_provider(program):
            with self.assertRaises(ProviderError) as caught:
                ClaudeCode(5).complete(base.MODEL, "instructions", "{}", base.SCHEMA)
        self.assertEqual(str(caught.exception), "Достигнут лимит Claude Code.")

    def test_an_answer_over_the_output_limit_is_told_from_other_failures(self):
        envelope = {"type": "result", "subtype": "success", "is_error": True, "usage": {}, "result":
                    "API Error: Claude's response exceeded the 32000 output token maximum."}
        with self.python_provider(f"import sys; sys.stdout.write({json.dumps(envelope)!r}); sys.exit(1)"):
            with self.assertRaisesRegex(AnswerTooLong, "batch_chars"):
                ClaudeCode(5).complete(base.MODEL, "instructions", "{}", base.SCHEMA)

    def test_an_answer_in_plain_words_is_sent_back_for_a_correction(self):
        for result, expected in (("Вот перевод: он ушёл.", InvalidStructuredOutput), ("", ProviderError)):
            envelope = {"type": "result", "subtype": "success", "is_error": False, "usage": {}, "result": result}
            with self.subTest(result), self.python_provider(f"print({json.dumps(envelope)!r})"):
                with self.assertRaises(ProviderError) as caught:
                    ClaudeCode(5).complete(base.MODEL, "instructions", "{}", base.SCHEMA)
                self.assertIs(type(caught.exception), expected)

    def test_damaged_output_of_a_successful_run_is_still_refused(self):
        program = 'import sys; sys.stdout.buffer.write(b"\\xff\\xfe")'
        with self.python_provider(program):
            with self.assertRaisesRegex(ProviderError, "повреждённый UTF-8"):
                ClaudeCode(5).complete(base.MODEL, "instructions", "{}", base.SCHEMA)

    @skipIf(os.name != "posix", "Отдельная группа процессов есть только в POSIX")
    def test_a_detached_child_holding_the_output_does_not_cost_the_answer(self):
        with TemporaryDirectory() as directory:
            marker = Path(directory, "child.pid")
            program = f"""
import subprocess, sys
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
open({str(marker)!r}, "w").write(str(child.pid))
sys.stdout.write({SUCCESS!r})
sys.stdout.flush()
"""
            try:
                with self.python_provider(program):
                    started = monotonic()
                    result = ClaudeCode(10).complete(base.MODEL, "instructions", "{}", base.SCHEMA)
                    elapsed = monotonic() - started
            finally:
                if marker.exists():
                    try:
                        os.kill(int(marker.read_text()), signal.SIGKILL)
                    except ProcessLookupError:
                        pass
        self.assertEqual(result, {"ok": True})
        self.assertLess(elapsed, 8)

    def test_a_relative_path_from_path_is_made_absolute(self):
        with TemporaryDirectory() as home, patch.dict("os.environ", {"CODEX_HOME": home}), patch(
            "ai_translator.provider.shutil.which", side_effect=lambda name: os.path.join("relbin", name),
        ):
            self.assertEqual(ClaudeCode(5).command[0], os.path.abspath(os.path.join("relbin", "claude")))
            self.assertEqual(Codex(5).executable, os.path.abspath(os.path.join("relbin", "codex")))


class EncodingNameTests(TestCase):
    def test_utf8_without_a_mark_is_not_called_utf8_sig(self):
        with TemporaryDirectory() as directory:
            plain, marked = Path(directory, "plain.txt"), Path(directory, "marked.txt")
            plain.write_bytes("第一章\n你好。\n".encode())
            marked.write_bytes(b"\xef\xbb\xbf" + "第一章\n你好。\n".encode())
            self.assertEqual(read_txt_document(plain).encoding, "utf-8")
            self.assertEqual(read_txt_document(marked).encoding, "utf-8-sig")
            self.assertEqual(read_txt_document(plain).lines, read_txt_document(marked).lines)


class ProgressTests(TestCase):
    def test_a_stage_stopped_by_the_limit_is_not_shown_as_started(self):
        test_translator.FakeCodex.calls = []
        with TemporaryDirectory() as directory, patch("ai_translator.pipeline.Codex", test_translator.FakeCodex):
            book = Path(directory, "book.txt")
            book.write_text("第一章\n她轻轻地推开门。\n", encoding="utf-8")
            output = io.StringIO()
            with redirect_stdout(output), redirect_stderr(output):
                status = cli(["translate", str(book), "-o", str(Path(directory, "out.txt")), "--max-calls", "1",
                              "--state", str(Path(directory, "cache.sqlite3"))])
        log = output.getvalue()
        self.assertEqual(status, 3, log)
        self.assertIn("Глоссарий 1/1", log)
        self.assertNotIn("Перевод 1/1", log)
