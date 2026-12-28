"""Chinese text pasted into the field of the book becomes a TXT book."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_fixes_desktop as base
from test_fixes_desktop import QApplication

TEXT = "第一章：初见\r\n\r\n　　他走了很久，天色慢慢暗了下来，远处亮起了一盏灯。\r\n　　她来了。"


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class PasteTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window
    _until = base.DesktopFixTests._until

    def paste(self, text, answer):
        QApplication.clipboard().setText(text)
        with patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=(str(answer) if answer else "", "")) as dialog:
            self.window.source.selectAll()
            self.window.source.paste()
            QApplication.processEvents()
        return dialog

    def test_the_text_becomes_a_book(self):
        before = self.window.source.text()
        dialog = self.paste(TEXT, None)
        self.assertEqual(self.window.source.text(), before)
        self.assertEqual(Path(dialog.call_args[0][2]).name, "第一章：初见.txt")
        target = Path(self.directory, "глава")
        self.paste(TEXT, target)
        book = target.with_name("глава.txt")
        self.assertEqual(self.window.source.text(), str(book))
        self.assertEqual(book.read_bytes().decode(), "第一章：初见\n\n　　他走了很久，天色慢慢暗了下来，远处亮起了一盏灯。\n　　她来了。\n")
        with patch("ai_translator.desktop.dialogs._confirm_replace", return_value=False) as ask:
            self.paste("他又走了很久，天色慢慢暗了下来，远处亮起了一盏灯。", target)
        ask.assert_called_once()
        self.assertIn("她来了", book.read_text(encoding="utf-8"))

    def test_a_path_and_a_few_words_stay(self):
        long_name = "/книги/" + "雪夜" * 15 + ".epub"
        for text in (str(self.directory / "雪夜.txt"), "他走了。", long_name, "/книги/book.txt"):
            with self.subTest(text):
                self.paste(text, None).assert_not_called()
                self.assertEqual(self.window.source.text(), text)
        # Typing goes on while the clipboard still holds a text.
        QApplication.clipboard().setText(TEXT)
        self.window.source.setText("/книги/" + "雪" * 30)
        self.window.source.textEdited.emit(self.window.source.text())
        self.assertEqual(self.window.source.text(), "/книги/" + "雪" * 30)
