"""A document or a folder named by a path opens as a dropped one does, and the sections of the form fold."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_fixes_desktop as base
from test_fixes_desktop import QApplication

if QApplication is not None:
    from PySide6.QtCore import Qt, QUrl
    from PySide6.QtTest import QTest


class WindowCase(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window

    def file(self, name, text="第一章 雪\n\n他走了。\n"):
        path = self.directory / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class PathTests(WindowCase):
    def typed(self, text):
        self.window.source.clear()
        QTest.keyClicks(self.window.source, text)

    def test_quotes_and_addresses_of_a_file_manager(self):
        book = self.file("моя книга.txt")
        for text in (f'"{book}"', f"'{book}'", QUrl.fromLocalFile(str(book)).toString(QUrl.ComponentFormattingOption.FullyEncoded)):
            with self.subTest(text):
                self.window.source.clear()
                self.window.source.insert(text)
                self.window.source.textEdited.emit(text)
                self.assertEqual(Path(self.window.source.text()), book)
                self.assertTrue(self.window.run.isEnabled())

    def test_a_document_opens_by_enter(self):
        page = self.file("book.md")
        self.window.source.setText(str(page))
        self.assertIn("Нажмите Enter", self.window.status.text())
        with patch("ai_translator.desktop.QFileDialog.getSaveFileName", return_value=(str(self.directory / "book.txt"), "")):
            QTest.keyClick(self.window.source, Qt.Key.Key_Return)
            QTest.qWait(50)
        self.assertEqual(Path(self.window.source.text()), self.directory / "book.txt")
        self.assertTrue(self.window.run.isEnabled())

    def test_a_folder_opens_by_enter(self):
        for number in (1, 2):
            self.file(f"novel/{number}.txt", f"第{number}章 雪\n\n他走了。\n")
        self.window.source.setText(str(self.directory / "novel"))
        QTest.keyClick(self.window.source, Qt.Key.Key_Return)
        QTest.qWait(50)
        self.assertEqual(Path(self.window.source.text()).name, "novel.txt")

    def test_a_missing_file_is_named(self):
        self.window.source.setText(str(self.directory / "none.docx"))
        QTest.keyClick(self.window.source, Qt.Key.Key_Return)
        self.assertIn("Файл не найден", self.window.status.text())

    def test_the_command_line_takes_documents_too(self):
        page, book = self.file("book.md"), self.file("other.txt")
        with patch.object(self.window, "_join_chapters") as join:
            self.window.open_named(str(page))
            QTest.qWait(50)
        join.assert_called_once_with([page])
        self.window.open_named(str(book))
        self.assertEqual(Path(self.window.source.text()), book)


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class SectionTests(WindowCase):
    def test_a_folded_section_hides_its_rows_and_counts_what_is_set(self):
        window, form = self.window, self.window.form
        window.edit.setChecked(True)
        window.quality_heading.click()
        self.assertEqual(form.folded_sections(), ["Качество"])
        self.assertFalse(form.isRowVisible(window.edit) or form.isRowVisible(window.proofreading))
        self.assertTrue(form.isRowVisible(window.bilingual) and form.isRowVisible(window.quality_heading))
        self.assertEqual(window.quality_heading.text(), "Качество · задано: 2")
        # Another action does not open it, and its own rows come back with the section.
        window.operation.setCurrentIndex(window.operation.findData("fix"))
        self.assertFalse(form.isRowVisible(window.edit) or form.isRowVisible(window.mend))
        window.quality_heading.click()
        self.assertTrue(form.isRowVisible(window.edit))
        self.assertFalse(form.isRowVisible(window.mend))
        self.assertEqual(window.quality_heading.text(), "Качество")

    def test_the_next_window_keeps_the_sections_folded(self):
        self.window.run_heading.click()
        self.window._store_layout()
        other = self._open_window()
        self.assertEqual(other.form.folded_sections(), ["Ход работы"])

    def test_a_wrong_field_opens_its_section(self):
        window = self.window
        window.source.setText(str(self.file("book.txt")))
        window.save_glossary.setText(str(self.directory / "names.doc"))
        window.form.fold(["Имена и термины", "Ход работы"])
        window.start("translate")
        self.assertIn("Выходной глоссарий", window.status.text())
        self.assertEqual(window.form.folded_sections(), ["Ход работы"])
        window.save_glossary.clear()
        window.cache.setText(str(self.directory / "none" / "a.sqlite3"))
        window.start("translate")
        self.assertIn("Папка для файла кеша", window.status.text())
        self.assertEqual(window.form.folded_sections(), [])


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class WideTests(WindowCase):
    def test_the_book_takes_the_whole_window(self):
        window = self.window
        window.show()
        before = window.results.width()
        window.wide.click()
        QTest.qWait(20)
        self.assertTrue(window.options.isHidden())
        self.assertGreater(window.results.width(), before + 200)
        self.assertEqual(window.wide.text(), "Показать настройки")
        window.wide.click()
        QTest.qWait(20)
        self.assertEqual((window.options.isHidden(), window.wide.text(), window.results.width()), (False, "Скрыть настройки", before))

    def test_a_field_to_fill_brings_the_settings_back(self):
        window = self.window
        window._toggle_options()
        window.source.setText(str(self.file("book.txt")))
        window.start("fix")
        self.assertFalse(window.options.isHidden())
        self.assertIn("Укажите фразу", window.status.text())

    def test_the_next_window_shows_the_settings(self):
        self.window._toggle_options()
        self.window._store_layout()
        other = self._open_window()
        self.assertFalse(other.options.isHidden())
        other.show()
        self.assertGreater(other.options.width(), 200)
