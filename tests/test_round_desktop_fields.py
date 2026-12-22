"""Window fields: paths typed before the first book, deep files, the cache field, the one-run retry choice."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import sys
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_fixes_desktop as base
from test_fixes_desktop import QApplication, _worker

if QApplication is not None:
    from PySide6.QtTest import QTest

    from ai_translator.desktop import window_words


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class DesktopFieldTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window
    _until = base.DesktopFixTests._until

    def test_paths_typed_before_the_first_book_are_kept_for_it(self):
        self.ini = self.directory / "fresh.ini"
        window = self._open_window()
        self.addCleanup(self._close_window, window)
        window.glossary.setText(str(self.directory / "terms.json"))
        window.cache.setText(str(self.directory / "shared.sqlite3"))
        window.txt_map.setText(str(self.directory / "map.json"))
        window.encoding.setText("gb18030")
        window.source.setText(str(self.source))
        self.assertEqual(window.glossary.text(), str(self.directory / "terms.json"))
        self.assertEqual(window.cache.text(), str(self.directory / "shared.sqlite3"))
        self.assertEqual(window.txt_map.text(), str(self.directory / "map.json"))
        self.assertEqual(window.encoding.text(), "gb18030")
        # Another book still starts with its own fields, and the first book gets its own back.
        other = self.directory / "other.txt"
        other.write_text("他走了。\n", encoding="utf-8")
        window.source.setText(str(other))
        self.assertEqual((window.cache.text(), window.txt_map.text(), window.encoding.text()), ("", "", ""))
        window.source.setText(str(self.source))
        self.assertEqual(window.cache.text(), str(self.directory / "shared.sqlite3"))
        self.assertEqual(window.encoding.text(), "gb18030")

    def test_deeply_nested_files_are_reported_by_the_buttons(self):
        deep = self.directory / "deep.json"
        deep.write_text("[" * 200000 + "]" * 200000, encoding="utf-8")
        errors = []
        with patch.object(sys, "excepthook", lambda *exc: errors.append(exc[0])):
            self.window.glossary.setText(str(deep))
            self.window.edit_glossary.click()
            QTest.qWait(20)
            self.assertEqual(self.window.status.text(),
                             "Не удалось открыть глоссарий. Файл содержит слишком глубокую вложенность.")
            profile = self.directory / "deep.toml"
            profile.write_text("value = " + "[" * 200000 + "]" * 200000 + "\n", encoding="utf-8")
            with patch("ai_translator.desktop.QFileDialog.getOpenFileName", return_value=(str(profile), "")):
                self.window._choose_profile()
            self.assertIn("слишком глубокую вложенность", self.window.status.text())
            self.window.glossary.clear()
            self.window.txt_map.setText(str(deep))
            self.window._edit_txt_map()
            self.assertEqual(self.window.status.text(),
                             "Не удалось подготовить карту TXT. Файл содержит слишком глубокую вложенность.")
        self.assertEqual(errors, [])

    def test_the_cache_option_is_named_by_its_window_field(self):
        self.assertTrue(window_words("Удалите её или укажите кеш явно параметром --state.")
                        .endswith("укажите кеш явно в поле «Файл кеша»."))

    def test_an_estimate_checks_the_cache_folder_too(self):
        self.window.auto_glossary.setChecked(False)
        self.window.cache.setText(str(self.directory / "missing-dir" / "c.sqlite3"))
        self.window.inspect.click()
        self.assertIsNone(self.window.process)
        self.assertEqual(self.window.status.text(),
                         f"Папка для файла кеша не существует: {self.directory / 'missing-dir'}")

    def test_the_retry_of_kept_drafts_does_not_carry_over_to_another_book(self):
        self.window.edit.setChecked(True)
        self.window.retry_kept_drafts.setChecked(True)
        other = self.directory / "other.txt"
        other.write_text("他走了。\n", encoding="utf-8")
        self.window.source.setText(str(other))
        self.assertFalse(self.window.retry_kept_drafts.isChecked())

    def test_the_summary_counts_batches_with_kept_drafts(self):
        event = '{"event": "kept_drafts", "message": "x", "batches": 3}'
        with patch("ai_translator.desktop.worker_command", _worker(f"print({event!r}, flush=True)\n")):
            self.window.start("translate")
            self._until(lambda: self.window.process is None)
        self.assertIn("Пакетов, где редактура или сверка не удалась: 3.", self.window.run_summary.toPlainText())
