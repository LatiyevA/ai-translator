"""Round 38: the worker ignores modules in the working folder, a written-out cache keeps its limit, Enter stays put."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from ai_translator.desktop import QApplication, QSettings, Window, worker_command
    from ai_translator.desktop_dialogs import GlossaryDialog
    from ai_translator.desktop_panels import ChapterPicker, TxtMapEditor
    from ai_translator.txt_reading import read_txt_document
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from PySide6.QtTest import QTest
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_QT") == "1":
        raise
    QApplication = None


@skipIf(QApplication is None, "PySide6 не установлен")
class WorkerTests(TestCase):
    def test_a_module_in_the_working_folder_does_not_shadow_the_standard_library(self):
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        (folder / "queue.py").write_text("raise ImportError('shadowed')\n", encoding="utf-8")
        program, arguments = worker_command(["-m", "ai_translator.cli", "doctor", "--help"])
        self.assertEqual(arguments[:2], ["-P", "-m"])
        run = subprocess.run([program, *arguments], cwd=folder, capture_output=True, encoding="utf-8",
                             timeout=60, check=False)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("shadowed", run.stderr)


@skipIf(QApplication is None, "PySide6 не установлен")
class WindowTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        prefs = QSettings(str(self.directory / "desktop.ini"), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=prefs):
            self.window = Window()
        self.addCleanup(self._close, self.window)

    def _close(self, window):
        if window.process is not None:
            window.cancel()
            window.process.waitForFinished(5000)
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_a_cache_name_beside_the_book_keeps_the_total_limit(self):
        window = self.window
        book = self.directory / "book.txt"
        book.write_text("他走了。\n", encoding="utf-8")
        window.source.setText(str(book))
        window.cache.setText("mycache.sqlite3")
        window.total_budget_mode.setCurrentIndex(1)
        window.total_budget.setValue(7)
        started = []
        with patch("ai_translator.desktop.worker_command",
                   lambda args: started.append(args) or (sys.executable, ["-c", "pass"])):
            window.start("translate")
        self.assertEqual(window.cache.text(), str(self.directory / "mycache.sqlite3"))
        self.assertEqual(window.total_budget_mode.currentIndex(), 1)
        self.assertTrue(started)
        arguments = started[0]
        self.assertEqual(arguments[arguments.index("--max-total-calls") + 1], "7")

    def press_enter(self, dialog, widget):
        dialog.show()
        widget.setFocus()
        QTest.keyClick(widget, Qt.Key.Key_Return)
        QCoreApplication.processEvents()

    def test_enter_in_the_glossary_search_adds_no_suggested_terms(self):
        dialog = GlossaryDialog(None, self.window, suggestions={"王小明": {"ru": "Ван Сяомин"}})
        self.addCleanup(dialog.deleteLater)
        rows = dialog.table.rowCount()
        self.press_enter(dialog, dialog.search)
        self.assertEqual(dialog.table.rowCount(), rows)
        self.assertTrue(dialog.isVisible())

    def test_enter_in_the_map_search_does_not_save(self):
        source = self.directory / "map.txt"
        source.write_text("第一章\n他走了。\n又来了。\n", encoding="utf-8")
        saved = []
        editor = TxtMapEditor(read_txt_document(source), {}, self.window, source=source,
                              save=lambda *args: saved.append(args))
        self.addCleanup(editor.deleteLater)
        editor.search.setText("又")
        self.press_enter(editor, editor.search)
        self.assertEqual(saved, [])
        self.assertTrue(editor.isVisible())

    def test_enter_in_the_chapter_search_keeps_the_picker_open(self):
        picker = ChapterPicker([{"number": 1, "title": "Глава", "units": 1}], {1}, self.window)
        self.addCleanup(picker.deleteLater)
        picker.search.setText("Гл")
        self.press_enter(picker, picker.search)
        self.assertTrue(picker.isVisible())

    def test_enter_on_a_focused_button_presses_that_button(self):
        picker = ChapterPicker([{"number": 1, "title": "Глава", "units": 1}], set(), self.window)
        self.addCleanup(picker.deleteLater)
        self.press_enter(picker, picker.select_visible)
        self.assertTrue(picker.isVisible())
        self.assertEqual(picker.model.checked, {1})
