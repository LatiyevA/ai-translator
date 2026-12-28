"""A file whose extension says another format than its contents."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import zipfile
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest import TestCase

import test_fixes_formats as books
from ai_translator.contents import disguised
from ai_translator.formats import read_book, unsupported_format
from ai_translator.joining import is_archive, join_archive
from ai_translator.webpage import story_lines

FB2 = '<?xml version="1.0" encoding="utf-8"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><body><section><p>他来了。</p></section></body></FictionBook>'


class ContentsTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.epub = self.folder / "книга.epub"
        books.write_epub(self.epub, [("c1.xhtml", books.xhtml("<p>他来了。</p>"))])

    def file(self, name: str, data: bytes | str) -> Path:
        path = self.folder / name
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
        return path

    def test_an_epub_under_another_name(self):
        for name, right in (("a.epub.zip", "a.epub"), ("a.txt", "a.epub"), ("a", "a.epub"), ("a.b.fb2", "a.b.epub"), ("Том 1. Снег", "Том 1. Снег.epub"), ("a.zip", "a.epub")):
            path = self.folder / name
            copyfile(self.epub, path)
            with self.subTest(name), self.assertRaisesRegex(ValueError, f"«{name}» книга EPUB. Переименуйте его в «{right}»"):
                read_book(path)
            self.assertFalse(is_archive(path))
        with self.assertRaisesRegex(ValueError, "книга EPUB"):
            copyfile(self.epub, self.folder / "b.docx")
            story_lines(self.folder / "b.docx")
        self.assertIsNone(disguised(self.epub))

    def test_other_formats(self):
        self.assertIn("«a.fb2»", disguised(self.file("a.xml", FB2)) or "")
        self.assertIn("«a.fb2»", disguised(self.file("a.txt", FB2)) or "")
        self.assertIn("«a.pdf»", disguised(self.file("a.txt", b"%PDF-1.7")) or "")
        self.assertIn("«a.rtf»", disguised(self.file("a.txt", b"{\\rtf1 }")) or "")
        self.assertIn("страница сайта", disguised(self.file("a.epub", "<!DOCTYPE html><html>404</html>")) or "")
        for name, data in (("a.fb2", FB2), ("a.txt", "他来了。"), ("a.doc", b"{\\rtf1 }"), ("a.html", "<html>"), ("a.txt", "<html>他</html>"), ("a.zip", b"PK\x03\x04")):
            with self.subTest(name):
                self.assertIsNone(disguised(self.file(name, data)))

    def test_an_empty_file(self):
        self.assertIn("«a.txt» пуст", disguised(self.file("a.txt", b"")) or "")

    def test_an_archive_with_a_book_in_it(self):
        path = self.folder / "архив.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.write(self.epub, "книга.epub")
            archive.writestr("readme.txt", "更多小说请访问网站")
        self.assertTrue(is_archive(path))
        with self.assertRaisesRegex(ValueError, "В архиве лежит книга книга.epub. Распакуйте"):
            join_archive(path)
        with zipfile.ZipFile(self.folder / "b.zip", "w") as archive:
            archive.writestr("b.fb2", FB2)
        self.assertIn("«b.fb2.zip»", disguised(self.folder / "b.zip") or "")
        with zipfile.ZipFile(self.folder / "c.fb2.zip", "w") as archive:
            archive.writestr("b.fb2", FB2)
        self.assertIsNone(disguised(self.folder / "c.fb2.zip"))

    def test_what_to_do_with_a_file_of_no_book(self):
        for name, advice in (("a.jpg", "распознайте"), ("a.pages", "сохраните как DOCX"), ("a.kfx", "AZW3"), ("a.xyz", "Подойдут и DOCX")):
            self.assertIn(advice, unsupported_format(Path(name)))
