"""Round 35: a refused edit keeps the draft, a refusal names its batch, agy's 401 asks to sign in, and the journal keeps warnings."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import os
import subprocess
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.provider import Antigravity, AuthenticationError, Model, ProviderError, ProviderRefusal, Usage

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from ai_translator.desktop import QApplication, QSettings, Window
    from PySide6.QtCore import QCoreApplication, QEvent
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_QT") == "1":
        raise
    QApplication = None

SCHEMA = {"type": "object", "properties": {"translations": {"type": "array"}}, "required": ["translations"],
          "additionalProperties": False}


class Backend:
    refuse: str = ""
    calls: list = []

    def __init__(self, timeout):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        stage = "edit" if "draft" in payload else "translate"
        Backend.calls.append(stage)
        if stage == Backend.refuse:
            raise ProviderRefusal("Провайдер отклонил запрос.")
        text = {"translate": "Он ушёл.", "edit": "Он вышел."}[stage]
        return {"translations": [{"id": block["id"], "text": text} for block in payload["blocks"]]}


class RefusalTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.book = self.folder / "book.txt"
        self.book.write_text("他走了。\n", encoding="utf-8")
        Backend.calls = []

    def run_command(self, *arguments):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: Backend(timeout)), \
                redirect_stdout(stdout), redirect_stderr(stderr):
            status = cli(["translate", "--no-auto-glossary", *arguments,
                          "-o", str(self.folder / "out.txt"), str(self.book)])
        return status, stdout.getvalue() + stderr.getvalue()

    def test_a_refused_edit_keeps_the_draft_and_is_not_sent_again(self):
        Backend.refuse = "edit"
        status, output = self.run_command("--edit")
        self.assertEqual(status, 0, output)
        self.assertEqual((self.folder / "out.txt").read_text(encoding="utf-8"), "Он ушёл.\n")
        self.assertIn("Пакетов, где редактура или сверка не удалась: 1", output)
        self.assertNotIn("дважды", output)
        Backend.calls = []
        status, output = self.run_command("--edit", "--force")
        self.assertEqual(status, 0, output)
        self.assertEqual(Backend.calls, [])

    def test_a_refused_translation_names_its_batch(self):
        Backend.refuse = "translate"
        status, output = self.run_command()
        self.assertNotEqual(status, 0)
        self.assertIn("Провайдер отклонил запрос. Пакет 1 из 1", output)


class AntigravityTests(TestCase):
    def run_agy(self, code, envelope, stderr=""):
        with patch("ai_translator.provider.shutil.which", return_value="/fake/agy"), patch(
            "ai_translator.provider._run_cli",
            return_value=subprocess.CompletedProcess([], code, json.dumps({"event": "result", "result": envelope}),
                                                     stderr),
        ):
            backend = Antigravity(25)
            try:
                backend.complete(Model("test-model"), "instructions", "{}", SCHEMA)
            finally:
                self.usage = backend.usage

    def test_an_expired_google_sign_in_asks_to_sign_in_again(self):
        text = "[401 UNAUTHENTICATED] Request had invalid authentication credentials."
        with self.assertRaisesRegex(AuthenticationError, "agy"):
            self.run_agy(1, {"status": "ERROR", "error": text})
        with self.assertRaisesRegex(AuthenticationError, "agy"):
            self.run_agy(1, {"status": "ERROR"}, stderr=text)

    def test_the_tokens_of_an_unused_answer_are_counted(self):
        with self.assertRaisesRegex(ProviderError, "числом ходов"):
            self.run_agy(0, {"status": "SUCCESS", "num_turns": 2, "structured_output": {},
                             "usage": {"input_tokens": 5000, "output_tokens": 800}})
        self.assertEqual((self.usage.input, self.usage.output), (5000, 800))


@skipIf(QApplication is None, "PySide6 не установлен")
class JournalTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        prefs = QSettings(str(self.directory / "desktop.ini"), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=prefs):
            self.window = Window()
        self.addCleanup(self._close, self.window)

    @staticmethod
    def _close(window):
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_progress_keeps_one_line_and_leaves_the_warnings(self):
        window = self.window
        window.job_matches_source = True
        window.log.clear()
        window.log.appendPlainText("Запуск перевода")
        window._handle_event({"event": "retry", "message": "Повтор запроса: HTTP 429"}, "")
        for batch in range(1, 1201):
            window._handle_event({"event": "progress", "message": f"Перевод {batch}/1200", "stage": "translate",
                                  "current": batch, "total": 1200}, "")
        window._handle_event({"event": "notice", "message": "Готово"}, "")
        self.assertEqual(window.log.toPlainText().splitlines(),
                         ["Запуск перевода", "Повтор запроса: HTTP 429", "Перевод 1200/1200", "Готово"])
