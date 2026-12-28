"""Round 27: the glossary editor offers only new terms and opens bare names beside the book."""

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
class GlossaryEditorTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()

    def window(self):
        prefs = QSettings(str(self.directory / "desktop.ini"), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=prefs):
            window = Window()
        self.addCleanup(self._close, window)
        return window

    def test_an_alias_already_in_the_file_is_not_offered(self):
        glossary = self.directory / "g.json"
        glossary.write_text(json.dumps({"赫敏": {"ru": "Гермиона", "aliases": ["妙丽"], "forms": []}},
                                       ensure_ascii=False), encoding="utf-8")
        dialog = desktop_dialogs.GlossaryDialog(glossary, None, suggestions={"妙丽": "Миона", "李明": "Ли Мин"})
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(list(dialog.suggestions), ["李明"])
        dialog._add_suggestions()
        output = self.directory / "out.json"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(output), "")):
            dialog._save()
        self.assertEqual(dialog.saved_path, output)

    def test_a_suggestion_is_not_added_twice_under_another_spelling(self):
        dialog = desktop_dialogs.GlossaryDialog(None, None, suggestions={
            "赫敏": {"ru": "Гермиона", "aliases": ["妙丽"], "forms": []}, "妙丽": "Миона"})
        self.addCleanup(dialog.deleteLater)
        dialog._add_suggestions()
        self.assertEqual([dialog._cell(row, 0).text() for row in range(dialog.table.rowCount())], ["赫敏"])

    def test_the_users_own_terms_are_not_offered_as_collected(self):
        window = self.window()
        book = self.directory / "Book.txt"
        book.write_text("哈利来了。\n", encoding="utf-8")
        own = self.directory / "own.json"
        own.write_text(json.dumps({"哈利": "Гарри"}, ensure_ascii=False), encoding="utf-8")
        window.source.setText(str(book))
        window.glossary.setText(str(own))
        with patch.object(window, "_profile_text", side_effect=ValueError("stop")):
            window.start("sample")
        window.collected_glossary = {"哈利": "Гарри", "李明": "Ли Мин"}
        self.assertEqual(window._collected_terms(), {"李明": "Ли Мин"})

    def test_a_bare_glossary_name_opens_beside_the_book(self):
        window = self.window()
        books = self.directory / "books"
        books.mkdir()
        (books / "Book.txt").write_text("哈利来了。\n", encoding="utf-8")
        (books / "canon.json").write_text(json.dumps({"哈利": "Гарри"}, ensure_ascii=False), encoding="utf-8")
        window.source.setText(str(books / "Book.txt"))
        window.glossary.setText("canon.json")
        opened = []

        def look(dialog):
            opened.append([dialog._cell(row, 0).text() for row in range(dialog.table.rowCount())])
            return QDialog.DialogCode.Rejected

        with patch.object(desktop_dialogs.GlossaryDialog, "exec", look):
            window._edit_glossary()
        self.assertEqual(opened, [["哈利"]])

    def test_a_bare_txt_map_name_means_the_file_beside_the_book(self):
        window = self.window()
        books = self.directory / "books"
        books.mkdir()
        (books / "Book.txt").write_text("第一章\n哈利来了。\n", encoding="utf-8")
        window.source.setText(str(books / "Book.txt"))
        window.txt_map.setText("Book.chapters.json")
        self.assertEqual(window._map_path(), books / "Book.chapters.json")
        self.assertIn(books / "Book.chapters.json", window._protected_inputs())

    def test_a_bare_txt_map_name_can_be_saved_over_itself(self):
        from ai_translator.txt_reading import read_txt_document

        window = self.window()
        books = self.directory / "books"
        books.mkdir()
        book = books / "Book.txt"
        book.write_text("第一章\n哈利来了。\n", encoding="utf-8")
        chapters = books / "Book.chapters.json"
        chapters.write_text(read_txt_document(book, None).map_content({1: "第一章"}), encoding="utf-8")
        window.source.setText(str(book))
        window.txt_map.setText("Book.chapters.json")

        class Editor:
            def __init__(self, document, anchors, parent, *, source, save):
                self.anchors, self.save, self.saved_path = anchors, save, None

            def exec(self):
                self.saved_path = self.save(self.anchors)
                return QDialog.DialogCode.Accepted

            def deleteLater(self):
                pass

        with patch("ai_translator.desktop.TxtMapEditor", Editor), \
                patch.object(QFileDialog, "getSaveFileName", return_value=(str(chapters), "")), \
                patch.object(desktop_dialogs, "_confirm_replace", return_value=True):
            window._edit_txt_map()
        self.assertEqual(window.status.text(), f"Карта сохранена · {chapters}")

    @staticmethod
    def _close(window):
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
