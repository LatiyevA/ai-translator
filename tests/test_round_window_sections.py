"""Round 228: the window shows only the settings that the chosen action and book have."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import re
from unittest import TestCase, skipIf

import test_fixes_desktop as base
from test_fixes_desktop import QApplication


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class SectionTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window

    def shown(self, *names):
        return [name for name in names if self.window.form.isRowVisible(getattr(self.window, name))]

    def choose(self, action):
        self.window.operation.setCurrentIndex(self.window.operation.findData(action))

    def test_every_action_has_its_own_rows(self):
        names = ("batches", "chapter_row", "chapter_search", "fix_phrase", "old_name", "new_name", "proofreading", "mend", "bilingual", "book_heading")
        for action, wanted in (("translate", ["proofreading", "mend", "bilingual", "book_heading"]), ("sample", ["batches", "chapter_row", "proofreading"]),
                               ("fix", ["fix_phrase", "bilingual", "book_heading"]),
                               ("rename", ["old_name", "new_name", "bilingual", "book_heading"]), ("glossary", [])):
            with self.subTest(action):
                self.choose(action)
                self.assertEqual(self.shown(*names), wanted)
        # There is something to search only once the contents are loaded.
        self.choose("sample")
        self.window._set_chapters([{"number": 1, "title": "雪", "units": 2}], None)
        self.window._update_form()
        self.assertEqual(self.shown("chapter_search", "chapter_count"), ["chapter_search", "chapter_count"])

    def test_the_settings_of_a_txt_go_with_the_txt(self):
        names = ("text_heading", "encoding", "txt_map_row", "txt_map_editor")
        self.assertEqual(self.shown(*names), list(names))
        self.window.source.setText(str(self.directory / "book.epub"))
        self.assertEqual(self.shown(*names), [])

    def test_messages_name_the_fields_as_the_window_does(self):
        from PySide6.QtWidgets import QAbstractButton, QLabel, QWidget

        from ai_translator.desktop import BUDGET_FIELDS, OPERATIONS, WINDOW_WORDS

        shown = set(OPERATIONS.values())
        for widget in self.window.findChildren(QWidget):
            shown.add(widget.accessibleName())
            if isinstance(widget, (QAbstractButton, QLabel)):
                shown.add(widget.text())
        named = [name for _, words in WINDOW_WORDS for name in re.findall("«([^»]+)»", words)] + list(BUDGET_FIELDS.values())
        # A column of another window.
        self.assertEqual(sorted(set(named) - shown), ["Пояснение для модели"])
