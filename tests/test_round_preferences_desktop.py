"""Round 16: damaged desktop preferences fall back to their defaults."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import os
from pathlib import Path
from time import monotonic
from tempfile import TemporaryDirectory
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


class Opened(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def open(self, ini: str) -> "Window":
        directory = Path(self.enterContext(TemporaryDirectory()))
        path = directory / "desktop.ini"
        path.write_text("[General]\n" + ini, encoding="utf-8")
        prefs = QSettings(str(path), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=prefs):
            window = Window()
        self.addCleanup(self._close, window)
        return window

    @staticmethod
    def _close(window):
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@skipIf(QApplication is None, "PySide6 не установлен")
class StoredPreferenceTests(Opened):
    def test_a_damaged_number_falls_back_to_its_default_instead_of_zero(self):
        window = self.open("budget=abc\nbatchSize=lots\nparallel=99\ntimeout=-5\nprecedingChars=x\n")
        self.assertEqual((window.budget.value(), window.batch_size.value(), window.parallel.value()), (20, 2400, 1))
        self.assertEqual(window.context_chars, (700, 400))
        self.assertGreater(window.timeout.value(), 0)

    def test_saved_numbers_are_kept(self):
        window = self.open("budget=-1\nbatchSize=5000\nparallel=3\nprecedingChars=0\nfollowingChars=900\n")
        self.assertEqual((window.budget.value(), window.batch_size.value(), window.parallel.value()), (-1, 5000, 3))
        self.assertEqual(window.context_chars, (0, 900))

    def test_a_damaged_window_layout_does_not_stop_the_window_from_opening(self):
        window = self.open("geometry=abc\nsplitter=xyz\n")
        self.assertGreater(window.width(), 0)

    def test_a_text_line_that_reads_back_as_a_list_is_ignored(self):
        window = self.open("fandom=Гарри Поттер, Мир\nstyle=a, b\n")
        self.assertEqual(window.fandom.text(), "")


@skipIf(QApplication is None, "PySide6 не установлен")
class RetryKeptDraftsTests(Opened):
    def test_the_retry_box_needs_editing_and_adds_its_option(self):
        window = self.open("")
        directory = Path(self.enterContext(TemporaryDirectory()))
        source = directory / "book.txt"
        source.write_text("雨来了。\n", encoding="utf-8")
        window.source.setText(str(source))
        window.edit.setChecked(False)
        self.assertFalse(window.retry_kept_drafts.isEnabled())
        window.edit.setChecked(True)
        self.assertTrue(window.retry_kept_drafts.isEnabled())
        config = directory / "profile.toml"
        config.write_text(window._profile_text(), encoding="utf-8")
        self.assertNotIn("--retry-kept-drafts", window._arguments("translate", config, source, directory / "o.txt", []))
        window.retry_kept_drafts.setChecked(True)
        self.assertIn("--retry-kept-drafts", window._arguments("translate", config, source, directory / "o.txt", []))
        self.assertIn("--retry-kept-drafts", window._arguments("inspect", config, source, directory / "o.txt", []))

    def test_the_summary_names_the_box_instead_of_the_option(self):
        window = self.open("")
        window.job_action = "translate"
        window.job_events = {"kept_drafts": {"message": "… --retry-kept-drafts.", "batches": 2}}
        window._finish_summary(True)
        summary = window.run_summary.toPlainText()
        self.assertIn("не удалась: 2.", summary)
        self.assertIn(window.retry_kept_drafts.text(), summary)
        self.assertNotIn("--retry-kept-drafts", summary)

    def run_once(self, window, action):
        directory = Path(self.enterContext(TemporaryDirectory()))
        source = directory / "notes.txt"
        # No Chinese text, so the run finishes without asking the provider anything.
        source.write_text("Hello\n", encoding="utf-8")
        window.source.setText(str(source))
        window.budget.setValue(0)
        window.edit.setChecked(True)
        window.retry_kept_drafts.setChecked(True)
        window.start(action)
        deadline = monotonic() + 20
        while window.process is not None and monotonic() < deadline:
            QTest.qWait(20)
        self.assertIsNone(window.process, window.log.toPlainText())

    def test_the_retry_box_is_cleared_after_a_translation(self):
        window = self.open("")
        self.run_once(window, "translate")
        self.assertFalse(window.retry_kept_drafts.isChecked())

    def test_the_retry_box_stays_checked_after_an_estimate(self):
        window = self.open("")
        self.run_once(window, "inspect")
        self.assertTrue(window.retry_kept_drafts.isChecked())
