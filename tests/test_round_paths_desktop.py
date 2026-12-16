"""Round 23: the window resolves the TXT map beside the book and keeps the retry choice after a failed run."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest import TestCase, skipIf
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from ai_translator.desktop import QApplication, QSettings, Window
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtTest import QTest
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_QT") == "1":
        raise
    QApplication = None


@skipIf(QApplication is None, "PySide6 не установлен")
class WindowTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        prefs = QSettings(str(self.directory / "desktop.ini"), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=prefs):
            self.window = Window()
        self.addCleanup(self._close)

    def _close(self):
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def run_once(self, action):
        self.window.start(action)
        deadline = monotonic() + 30
        while self.window.process is not None and monotonic() < deadline:
            QTest.qWait(20)
        self.assertIsNone(self.window.process, self.window.log.toPlainText())

    def test_a_bare_txt_map_name_means_the_file_beside_the_book(self):
        book = self.directory / "book.txt"
        book.write_text("Hello\n", encoding="utf-8")
        elsewhere = self.enterContext(TemporaryDirectory())
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(elsewhere)
        self.window.source.setText(str(book))
        self.window.txt_map.setText("book.chapters.json")
        self.window.budget.setValue(0)
        self.run_once("inspect")
        self.assertEqual(self.window.txt_map.text(), str(self.directory / "book.chapters.json"))

    def test_the_retry_choice_stays_after_a_failed_translation(self):
        book = self.directory / "book.txt"
        book.write_text("第一章\n他走了。\n", encoding="utf-8")
        self.window.source.setText(str(book))
        self.window.auto_glossary.setChecked(False)
        # No requests are allowed, so the run stops before asking the provider anything.
        self.window.budget.setValue(0)
        self.window.edit.setChecked(True)
        self.window.retry_kept_drafts.setChecked(True)
        self.run_once("translate")
        self.assertNotEqual(self.window.status.text(), "Готово.")
        self.assertTrue(self.window.retry_kept_drafts.isChecked())
