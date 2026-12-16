"""Regression tests for the desktop and CLI fixes of the December 16 review round."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import os
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator.cli import main as cli

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from ai_translator.desktop import QApplication, QSettings, Window
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QFileDialog, QPushButton
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_QT") == "1":
        raise
    QApplication = None


def run_cli(*args):
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        try:
            status = cli(list(map(str, args)))
        except SystemExit as exit_:
            status = exit_.code
    return status, stdout.getvalue(), stderr.getvalue()


class CommandLineTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.source = Path(temporary.name) / "book.txt"
        self.source.write_text("第一章\n她轻轻地推开门。\n第二章\n他看着窗外的雨。\n", encoding="utf-8")

    def test_zero_and_negative_positions_are_usage_errors(self):
        for args in (("--start-batch", "0"), ("--start-batch", "-1"), ("--batches", "0"),
                     ("--chapter", "0"), ("--chapter", "-2")):
            with self.subTest(args=args):
                status, _, stderr = run_cli("inspect", "--for", "sample", self.source, *args)
                self.assertEqual(status, 2, stderr)
                self.assertIn(args[0], stderr)

    def test_usage_names_the_program(self):
        status, stdout, _ = run_cli("--version")
        self.assertEqual(status, 0)
        self.assertTrue(stdout.startswith("ai-translator "), stdout)

    def test_plan_lists_only_the_stages_that_run(self):
        status, stdout, stderr = run_cli("inspect", self.source, "--no-auto-glossary", "--json-events",
                                         "--state", self.source.with_suffix(".sqlite3"))
        self.assertEqual(status, 0, stderr)
        plan = next(json.loads(line) for line in stdout.splitlines() if '"plan"' in line)
        self.assertNotIn("редактура", plan["message"])
        self.assertNotIn("глоссарий", plan["message"])
        self.assertIn("перевод: 1", plan["message"])
        status, stdout, stderr = run_cli("inspect", self.source, "--edit", "--json-events",
                                         "--state", self.source.with_suffix(".sqlite3"))
        self.assertEqual(status, 0, stderr)
        plan = next(json.loads(line) for line in stdout.splitlines() if '"plan"' in line)
        self.assertIn("глоссарий: 1", plan["message"])
        self.assertIn("редактура: 1", plan["message"])


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class DesktopRoundTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        prefs = QSettings(str(self.directory / "desktop.ini"), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=prefs):
            self.window = Window()
        self.window.show()
        self.addCleanup(self._close)

    def _close(self):
        window = self.window
        if window.process is not None:
            window.cancel()
            self._until(lambda: window.process is None)
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def _until(self, condition, timeout=20):
        deadline = monotonic() + timeout
        while not condition() and monotonic() < deadline:
            QTest.qWait(20)
        self.assertTrue(condition(), self.window.log.toPlainText())

    def test_encoding_stays_with_its_book(self):
        window = self.window
        first, second = self.directory / "a.txt", self.directory / "b.txt"
        for path in (first, second):
            path.write_text("她轻轻地推开门。\n", encoding="utf-8")
        window.source.setText(str(first))
        window.encoding.setText("gb18030")
        window.source.setText(str(second))
        self.assertEqual(window.encoding.text(), "")
        window.source.setText(str(first))
        self.assertEqual(window.encoding.text(), "gb18030")

    def test_sample_survives_a_look_at_another_action(self):
        window = self.window
        source = self.directory / "book.txt"
        source.write_text("她轻轻地推开门。\n", encoding="utf-8")
        window.source.setText(str(source))
        window.auto_glossary.setChecked(False)
        window.operation.setCurrentIndex(window.operation.findData("sample"))
        output = self.directory / "book.sample.ru.txt"
        code = (
            "import json, sys, pathlib\n"
            f"pathlib.Path({str(output)!r}).write_text('x', encoding='utf-8')\n"
            "print(json.dumps({'event': 'sample_pair', 'message': '', 'original': '她', 'translation': 'Она'}), flush=True)\n"
            f"print(json.dumps({{'event': 'output', 'message': 'ok', 'path': {str(output)!r}}}), flush=True)\n"
        )
        with patch("ai_translator.desktop.worker_command", lambda args: (sys.executable, ["-c", code])):
            window.start("sample")
            self._until(lambda: window.process is None)
        self.assertEqual(len(window.preview.pairs), 1)
        self.assertTrue(window.open_result.isEnabled())
        window.operation.setCurrentIndex(window.operation.findData("translate"))
        self.assertFalse(window.open_result.isEnabled())
        window.operation.setCurrentIndex(window.operation.findData("sample"))
        self.assertEqual(len(window.preview.pairs), 1)
        self.assertTrue(window.open_result.isEnabled())
        # A changed sample setting still drops the old sample.
        window.start_batch.setValue(window.start_batch.value() + 1)
        self.assertEqual(len(window.preview.pairs), 0)

    def test_saving_a_zipped_fb2_keeps_both_extensions(self):
        window = self.window
        source = self.directory / "book.fb2.zip"
        source.write_bytes(b"")
        window.source.setText(str(source))
        window.operation.setCurrentIndex(window.operation.findData("translate"))
        buttons = [button for button in window.findChildren(QPushButton)
                   if button.accessibleName() == "Обзор: Сохранить в"]
        self.assertEqual(len(buttons), 1)
        chosen = str(self.directory / "перевод")
        with patch.object(QFileDialog, "getSaveFileName", return_value=(chosen, "")) as dialog:
            buttons[0].click()
        self.assertIn("*.fb2.zip", dialog.call_args.args[3])
        self.assertEqual(window.output.text(), chosen + ".fb2.zip")
