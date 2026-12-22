"""Book files read byte by byte: entities in legacy encodings, zip entry names, damaged compressed entries."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import test_fixes_formats as books
from ai_translator.formats import _xhtml_numeric_entities, read_book

FB2 = ('<?xml version="1.0" encoding="{encoding}"?>{doctype}'
       '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><description><title-info>'
       '<book-title>书</book-title><lang>zh</lang></title-info></description>'
       '<body><section><p>你&nbsp;好&mdash;</p></section></body></FictionBook>')


class Folder(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)


class EntityEncodingTests(Folder):
    def test_fb2_with_an_external_doctype_reads_html_entities(self):
        for doctype in ("", "<!DOCTYPE FictionBook>", '<!DOCTYPE FictionBook SYSTEM "FictionBook.dtd">'):
            with self.subTest(doctype=doctype):
                path = self.directory / "book.fb2"
                path.write_text(FB2.format(encoding="utf-8", doctype=doctype), encoding="utf-8")
                self.assertEqual(books.sources(read_book(path))[-1], ["你\u00a0好\u2014"])

    def test_fb2_in_a_legacy_encoding_reads_html_entities(self):
        path = self.directory / "book.fb2"
        text = (FB2.format(encoding="windows-1251", doctype="").replace("书", "&#20070;")
                .replace("你", "Глава &#20320;").replace("好", "&#22909;"))
        path.write_bytes(text.encode("cp1251"))
        self.assertEqual(books.sources(read_book(path))[-1], ["Глава 你\u00a0好\u2014"])

    def test_an_epub_page_in_latin_1_with_entities_does_not_stop_the_book(self):
        rights = ('<?xml version="1.0" encoding="iso-8859-1"?><!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml">'
                  '<head><title>c</title></head><body><p>&copy; Caf\xe9&nbsp;Press</p></body></html>').encode("latin-1")
        path = self.directory / "book.epub"
        books.write_epub(path, [("c0.xhtml", books.xhtml("<p>你好。</p>")), ("rights.xhtml", rights)])
        self.assertIn(["章", "你好。"], books.sources(read_book(path)))

    def test_entities_are_converted_without_decoding_the_page(self):
        self.assertEqual(_xhtml_numeric_entities("<p>Caf\xe9&nbsp;&amp;</p>".encode("latin-1")),
                         "<p>Caf\xe9&#160;&amp;</p>".encode("latin-1"))
        self.assertEqual(_xhtml_numeric_entities(b"<!-- &copy; --><![CDATA[&copy;]]>&copy;"),
                         b"<!-- &copy; --><![CDATA[&copy;]]>&#169;")
        utf16 = '<?xml version="1.0" encoding="utf-16"?><p>a&nbsp;b</p>'.encode("utf-16")
        self.assertEqual(_xhtml_numeric_entities(utf16).decode("utf-16"),
                         '<?xml version="1.0" encoding="utf-16"?><p>a&#160;b</p>')


class ZipEntryTests(Folder):
    def test_a_cyrillic_cp866_name_is_not_read_as_gbk(self):
        from ai_translator.formats import _legacy_name

        for name in ("Мама.fb2", "Лето.fb2", "Отец.fb2", "Книга.fb2"):
            with self.subTest(name=name):
                stored = name.encode("cp866").decode("cp437")
                self.assertEqual(_legacy_name(stored), stored)
        for name in ("第一章.xhtml", "封面图片.jpg", "龘龍.png"):
            with self.subTest(name=name):
                self.assertEqual(_legacy_name(name.encode("gbk").decode("cp437")), name)

    def test_a_damaged_lzma_or_bzip2_entry_is_named(self):
        import zipfile

        for method in (zipfile.ZIP_LZMA, zipfile.ZIP_BZIP2):
            with self.subTest(method=method):
                path = self.directory / f"book{method}.epub"
                books.write_epub(path, [("c0.xhtml", books.xhtml("<p>你好。</p>"))])
                with zipfile.ZipFile(path, "a") as archive:
                    archive.writestr("OEBPS/image.bin", bytes(range(256)) * 200, compress_type=method)
                data = bytearray(path.read_bytes())
                with zipfile.ZipFile(path) as archive:
                    info = archive.getinfo("OEBPS/image.bin")
                start = info.header_offset + 30 + len(info.filename) + len(info.extra)
                for index in range(start + 10, start + 40):
                    data[index] ^= 0x5A
                path.write_bytes(data)
                with self.assertRaisesRegex(ValueError, "Файл OEBPS/image.bin в EPUB повреждён"):
                    read_book(path)
