"""Round 400: the title and the author of a book made of a TXT, given by the user."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import zipfile
from unittest import TestCase, skipIf

import test_fixes_desktop as base
import test_round_cover
from test_fixes_desktop import QApplication


class NamedBookTests(TestCase):
    setUp = test_round_cover.CoverTests.setUp
    run_cli = test_round_cover.CoverTests.run_cli

    def test_both_formats_carry_the_names(self):
        epub, fb2 = self.folder / "a.epub", self.folder / "a.fb2"
        self.run_cli("--title", " Снежная  ночь\x07 ", "--author", "Линь & Моу", "-o", epub)
        with zipfile.ZipFile(epub) as archive:
            package = archive.read("OEBPS/content.opf").decode()
            page = archive.read("OEBPS/title.xhtml").decode()
            self.assertIn("hyphens: auto", archive.read("OEBPS/style.css").decode())
        self.assertIn("<dc:title>Снежная ночь</dc:title><dc:creator>Линь &amp; Моу</dc:creator>", package)
        self.assertIn("<h1>Снежная ночь</h1>", page)
        self.run_cli("--title=Снежная ночь", "-o", fb2)
        self.assertIn("<book-title>Снежная ночь</book-title>", fb2.read_text(encoding="utf-8"))

    def test_an_empty_name_leaves_the_one_of_the_book(self):
        epub = self.folder / "a.epub"
        self.run_cli("--title= ", "-o", epub)
        with zipfile.ZipFile(epub) as archive:
            self.assertIn("<dc:title>a</dc:title>", archive.read("OEBPS/content.opf").decode())

    def test_other_books_refuse_them(self):
        for option in ("--title", "--author"):
            self.assertIn("EPUB, FB2, DOCX или HTML", self.run_cli(option, "Имя", code=2))
        epub = self.folder / "a.epub"
        self.run_cli("-o", epub)
        self.assertIn("название уже своё", self.run_cli("--title", "Имя", book=epub, code=2))


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class NamedBookInTheWindowTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window

    def test_the_fields_belong_to_a_book_made_of_a_txt(self):
        window = self.window

        def asked():
            return [argument for argument in window._arguments("translate", self.directory / "settings.toml", self.source, self.directory / "x", [])
                    if argument.startswith(("--title", "--author"))]

        window.title.setText(" Ночь ")
        window.author.setText("Линь")
        self.assertFalse(window.form.isRowVisible(window.title))
        self.assertEqual(asked(), [])
        window.book_format.setCurrentIndex(window.book_format.findData(".epub"))
        window.book_format.activated.emit(window.book_format.currentIndex())
        self.assertTrue(window.form.isRowVisible(window.author))
        self.assertEqual(asked(), ["--title=Ночь", "--author=Линь"])
        window.source.setText(str(self.directory / "другая.txt"))
        self.assertEqual((window.title.text(), window.author.text()), ("", ""))
