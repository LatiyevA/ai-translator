"""Round 143: the window offers EPUB and FB2 for the translation of a TXT."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_fixes_desktop as base
from test_fixes_desktop import QApplication, _worker


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class BookFormatTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window
    _until = base.DesktopFixTests._until

    def choose(self, extension):
        window = self.window
        window.book_format.setCurrentIndex(window.book_format.findData(extension))
        window.book_format.activated.emit(window.book_format.currentIndex())

    def offered(self):
        return self.window.form.isRowVisible(self.window.book_format)

    def test_the_chosen_format_names_the_file_and_is_remembered(self):
        window = self.window
        self.assertTrue(self.offered())
        self.choose(".epub")
        self.assertEqual(window.output.placeholderText(), str(self.source.with_suffix(".ru.epub")))
        self.assertEqual(window.preferences.value("bookFormat"), ".epub")
        with patch("ai_translator.desktop.worker_command", side_effect=_worker("")) as command:
            window.start("translate")
            self._until(lambda: window.process is None)
        self.assertIn(f"--output={self.source.with_suffix('.ru.epub')}", command.call_args.args[0])

    def test_a_typed_path_and_the_choice_agree(self):
        window = self.window
        window.output.setText(str(self.directory / "снег.fb2.zip"))
        self.assertEqual(window.book_format.currentData(), ".fb2.zip")
        self.assertIsNone(window.preferences.value("bookFormat"))
        self.choose(".epub")
        self.assertEqual(window.output.text(), str(self.directory / "снег.epub"))
        window.output.setText(str(self.directory / "снег.mobi"))
        with patch("ai_translator.desktop.worker_command") as command:
            window.start("translate")
        command.assert_not_called()
        self.assertIn(".TXT или .EPUB", window.status.text())

    def test_other_books_and_actions_offer_no_format(self):
        window = self.window
        self.choose(".epub")
        for action, suffix, offered in (("sample", ".sample.ru.txt", False), ("glossary", ".glossary.json", False),
                                        ("partial", ".part.ru.epub", True)):
            with self.subTest(action=action):
                window.operation.setCurrentIndex(window.operation.findData(action))
                self.assertEqual(self.offered(), offered)
                self.assertEqual(window.output.placeholderText(), str(self.source.with_suffix(suffix)))
        window.source.setText(str(self.directory / "книга.fb2"))
        # Another book keeps its own format until told otherwise, and the choice for a TXT stays remembered.
        self.assertEqual((self.offered(), window.book_format.currentData()), (True, ".fb2"))
        self.assertEqual(Path(window.output.placeholderText()).name, "книга.part.ru.fb2")
        self.assertFalse(window.form.isRowVisible(window.title))
        self.choose(".docx")
        self.assertEqual(Path(window.output.placeholderText()).name, "книга.part.ru.docx")
        self.assertTrue(window.form.isRowVisible(window.title))
        window.source.setText(str(self.source))
        self.assertEqual(window.book_format.currentData(), ".epub")

    def test_the_file_dialog_offers_every_format(self):
        window = self.window
        with patch("ai_translator.desktop.QFileDialog.getSaveFileName",
                   return_value=(str(self.directory / "снег"), "EPUB (*.epub)")) as dialog:
            next(button for button in window.findChildren(type(window.source_browse))
                 if button.accessibleName() == "Обзор: Сохранить в").click()
        self.assertEqual(dialog.call_args.args[3], "TXT (*.txt);;EPUB (*.epub);;FB2 (*.fb2);;FB2.ZIP (*.fb2.zip);;DOCX (*.docx);;HTML (*.html);;PDF (*.pdf);;ZIP (*.zip)")
        self.assertEqual(window.output.text(), str(self.directory / "снег.epub"))

    def test_a_bilingual_book_has_a_name_of_its_own(self):
        window = self.window
        window.bilingual.setChecked(True)
        window.name_list.setChecked(True)
        window.footnotes.setChecked(True)
        self.assertEqual(window.output.placeholderText(), str(self.source.with_suffix(".zh-ru.txt")))
        for action, wanted in (("translate", True), ("partial", True), ("fix", True), ("sample", False), ("inspect", False)):
            with self.subTest(action=action):
                args = window._arguments(action, self.directory / "settings.toml", self.source, self.directory / "x.txt", [])
                self.assertEqual("--bilingual" in args, wanted)
                self.assertEqual("--name-list" in args, wanted)
                self.assertEqual("--footnotes" in args, wanted)
        window.operation.setCurrentIndex(window.operation.findData("sample"))
        self.assertFalse(window.form.isRowVisible(window.bilingual) or window.form.isRowVisible(window.footnotes))

    def test_sure_slips_are_mended_only_with_the_check(self):
        window = self.window

        def asked(action="translate"):
            return "--mend" in window._arguments(action, self.directory / "settings.toml", self.source, self.directory / "x.txt", [])

        self.assertFalse(asked())
        window.mend.setChecked(True)
        self.assertTrue(asked() and window.mend.isEnabled())
        self.assertTrue(window.mend_doubts.isEnabled())
        window.mend_doubts.setChecked(True)
        self.assertIn("--mend-of=meaning_changed,number_changed", window._arguments("translate", self.directory / "settings.toml", self.source, self.directory / "x.txt", []))
        window.mend.setChecked(False)
        self.assertFalse(window.mend_doubts.isEnabled() or asked())
        window.mend.setChecked(True)
        self.assertFalse(asked("sample") or asked("partial"))
        window.proofreading.setChecked(False)
        self.assertFalse(asked() or window.mend.isEnabled())
