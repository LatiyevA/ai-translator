"""Round 24: a glossary that the last run collected can be edited and saved back over itself."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from ai_translator import desktop_dialogs
    from ai_translator.desktop import QApplication, QSettings, Window
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QDialog, QFileDialog
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_QT") == "1":
        raise
    QApplication = None


@skipIf(QApplication is None, "PySide6 не установлен")
class CollectedGlossaryTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_the_collected_glossary_is_saved_in_place(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        prefs = QSettings(str(directory / "desktop.ini"), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=prefs):
            window = Window()
        self.addCleanup(self._close, window)
        book = directory / "Book.txt"
        book.write_text("哈利来了。\n", encoding="utf-8")
        glossary = directory / "Book.glossary.json"
        glossary.write_text(json.dumps({"哈利": "Гарри"}, ensure_ascii=False), encoding="utf-8")
        window.source.setText(str(book))
        window.last_output = glossary  # a glossary collection run wrote this file
        window.glossary.setText(str(glossary))
        messages = []

        def save_in_place(dialog):
            dialog._cell(0, 2).setText("Гарри Поттер")
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(glossary), "")), \
                    patch.object(desktop_dialogs, "_confirm_replace", return_value=True):
                dialog._save()
            messages.append(dialog.message.text())
            return QDialog.DialogCode.Accepted if dialog.saved_path else QDialog.DialogCode.Rejected

        with patch.object(desktop_dialogs.GlossaryDialog, "exec", save_in_place):
            window._edit_glossary()
        self.assertEqual(messages, [""])
        self.assertIn("Гарри Поттер", glossary.read_text(encoding="utf-8"))
        # The book and its cache stay protected.
        self.assertIn(book, window._protected_inputs())

    def test_the_button_opens_the_names_of_the_series_when_there_is_no_glossary(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        series, own = directory / "серия.json", directory / "own.json"
        series.write_text('{"李梅": "Ли Мей"}', encoding="utf-8")
        own.write_text('{"王明": "Ван Мин"}', encoding="utf-8")
        prefs = QSettings(str(directory / "desktop.ini"), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=prefs):
            window = Window()
        self.addCleanup(self._close, window)
        window.series.setText(str(series))
        opened = []

        def save_in_place(dialog):
            opened.append(dialog.path)
            dialog._cell(0, 2).setText("Ли Мэй")
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(dialog.path), "")), \
                    patch.object(desktop_dialogs, "_confirm_replace", return_value=True):
                dialog._save()
            return QDialog.DialogCode.Accepted

        with patch.object(desktop_dialogs.GlossaryDialog, "exec", save_in_place):
            window._edit_glossary()
            self.assertEqual((window.series.text(), window.glossary.text()), (str(series), ""))
            self.assertEqual(json.loads(series.read_text(encoding="utf-8")), {"李梅": "Ли Мэй"})
            self.assertIn("ещё не начаты", window.status.text())
            window.glossary.setText(str(own))
            window._edit_glossary()
        self.assertEqual(opened, [series, own])

    def test_a_table_is_saved_as_json_beside_it(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        table = directory / "names.csv"
        table.write_text("李梅;Ли Мэй;девушка\n", encoding="utf-8")
        dialog = desktop_dialogs.GlossaryDialog(table, None)
        self.addCleanup(dialog.deleteLater)
        with patch.object(QFileDialog, "getSaveFileName", side_effect=lambda *arguments, **options: (arguments[2], "")):
            dialog._save()
        self.assertEqual(dialog.saved_path, directory / "names.json", dialog.message.text())
        self.assertEqual(json.loads(dialog.saved_path.read_text(encoding="utf-8")),
                         {"李梅": {"ru": "Ли Мэй", "strict": False, "forms": [], "note": "девушка"}})
        self.assertTrue(table.exists())

    def test_copied_rows_are_added(self):
        dialog = desktop_dialogs.GlossaryDialog(None, None)
        self.addCleanup(dialog.deleteLater)
        clipboard = QApplication.clipboard()
        self.addCleanup(clipboard.clear)
        clipboard.setText("李梅\tЛи Мэй\tдевушка\n张伟\tЧжан Вэй\n")
        dialog.paste_terms.click()
        self.assertEqual([[dialog._cell(row, column).text() for column in (0, 2, 5)] for row in range(dialog.table.rowCount())],
                         [["李梅", "Ли Мэй", "девушка"], ["张伟", "Чжан Вэй", ""]])
        clipboard.setText(json.dumps({"张伟": "Чжан Уэй", "王五": "Ван У"}, ensure_ascii=False))
        dialog.paste_terms.click()
        self.assertEqual((dialog.table.rowCount(), dialog._cell(1, 2).text()), (3, "Чжан Вэй"))
        self.assertIn("Добавлено терминов: 1. Уже были в глоссарии и остались прежними: 1.", dialog.message.text())
        clipboard.setText("просто слова")
        dialog.paste_terms.click()
        self.assertIn("Не удалось вставить термины", dialog.message.text())
        clipboard.clear()
        dialog.paste_terms.click()
        self.assertIn("нет текста", dialog.message.text())

    def test_the_editor_shows_where_the_book_has_the_term(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        prefs = QSettings(str(directory / "desktop.ini"), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=prefs):
            window = Window()
        self.addCleanup(self._close, window)
        book, glossary = directory / "Book.txt", directory / "terms.json"
        book.write_text("李梅走了，李梅花开了。\n" + "风" * 40 + "小梅来了。\n李梅笑了。\n", encoding="utf-8")
        glossary.write_text(json.dumps({"李梅": {"ru": "Ли Мэй", "strict": False, "aliases": ["小梅"]}, "王五": "Ван У"}), encoding="utf-8")
        window.source.setText(str(book))
        window.glossary.setText(str(glossary))
        shown = []

        def look(dialog):
            for row in (0, 1):
                dialog.table.setCurrentCell(row, 0)
                shown.append(dialog.places.text())
            return QDialog.DialogCode.Rejected

        with patch.object(desktop_dialogs.GlossaryDialog, "exec", look):
            window._edit_glossary()
            window.source.setText(str(directory / "нет.txt"))
            window._edit_glossary()
        self.assertEqual(shown, ["李梅 · упоминаний в книге: 4\n李梅走了，李梅花开了。\n…" + "风" * 30 + "小梅来了。",
                                 "王五 · в этой книге не встречается", "", ""])

    @staticmethod
    def _close(window):
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
