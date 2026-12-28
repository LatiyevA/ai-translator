"""Regression tests for the format fixes of the December 16 review round."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import struct
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from test_fixes_formats import translate_all, write_epub, xhtml

from ai_translator.formats import read_book

FB2 = ('<?xml version="1.0" encoding="utf-8"?><FictionBook xmlns="http://www.gribuser.ru/xmlns/fictionbook/2.0">'
       '<description><title-info><lang>zh</lang></title-info></description>'
       '<body><section><p>他走了。</p></section></body></FictionBook>')
NCX = ('<?xml version="1.0" encoding="utf-8"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
       '<head/><docTitle><text>书</text></docTitle><navMap><navPoint id="p1"><navLabel><text>第一章&nbsp;开始</text>'
       '</navLabel><content src="c0.xhtml"/></navPoint></navMap></ncx>')


def set_method(path: Path, name: str, method: int) -> None:
    """Rewrite the compression method of one entry in both its local and central headers."""
    data = bytearray(path.read_bytes())
    with zipfile.ZipFile(path) as archive:
        info = archive.getinfo(name)
    struct.pack_into("<H", data, info.header_offset + 8, method)
    position = data.find(b"PK\x01\x02")
    while position != -1:
        length = struct.unpack_from("<H", data, position + 28)[0]
        if bytes(data[position + 46:position + 46 + length]) == name.encode():
            struct.pack_into("<H", data, position + 10, method)
        position = data.find(b"PK\x01\x02", position + 4)
    path.write_bytes(bytes(data))


class RoundFormatTests(TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.directory = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def test_fb2_zip_from_macos_ignores_resource_forks(self):
        source = self.directory / "book.fb2.zip"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("book.fb2", FB2)
            archive.writestr("__MACOSX/._book.fb2", b"\x00\x05\x16\x07fork")
        book = read_book(source)
        self.assertEqual([unit.source for section in book.sections for unit in section], ["他走了。"])

    def test_unsupported_compression_is_refused_when_the_book_opens(self):
        source = self.directory / "book.epub"
        write_epub(source, [("c0.xhtml", xhtml("<p>他走了。</p>"))], files=[("OEBPS/font.ttf", b"font" * 64)])
        set_method(source, "OEBPS/font.ttf", 9)
        with self.assertRaisesRegex(ValueError, "OEBPS/font.ttf.*неподдерживаемым методом"):
            read_book(source)

    def test_gb_page_that_declares_its_charset_only_in_meta_is_read(self):
        source = self.directory / "book.epub"
        page = ('<html xmlns="http://www.w3.org/1999/xhtml"><head><meta charset="gbk"/><title>章</title></head>'
                '<body><p>他走了。</p></body></html>').encode("gb18030")
        write_epub(source, [("c0.xhtml", page)])
        book = read_book(source)
        self.assertIn("他走了。", [unit.source for section in book.sections for unit in section])
        output = self.directory / "out.epub"
        translate_all(book)
        book.write(output)
        with zipfile.ZipFile(output) as archive:
            written = archive.read("OEBPS/c0.xhtml").decode("utf-8")
        self.assertIn('<meta charset="utf-8"/>', written)

    def test_named_entities_in_the_ncx_are_accepted(self):
        source = self.directory / "book.epub"
        write_epub(source, [("c0.xhtml", xhtml("<p>他走了。</p>"))],
                   manifest='<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
                   spine_attributes=' toc="ncx"', files=[("OEBPS/toc.ncx", NCX.encode())])
        book = read_book(source)
        self.assertIn("第一章\xa0开始", [unit.source for section in book.sections for unit in section])

    def test_cover_without_chinese_text_gets_the_russian_language(self):
        source = self.directory / "book.epub"
        cover = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" xml:lang="zh-CN">'
                 '<head><title>cover</title></head><body><img src="cover.jpg" alt=""/></body></html>')
        write_epub(source, [("cover.xhtml", cover), ("c0.xhtml", xhtml("<p>他走了。</p>"))])
        book = read_book(source)
        translate_all(book)
        output = self.directory / "out.epub"
        book.write(output)
        with zipfile.ZipFile(output) as archive:
            self.assertIn('xml:lang="ru"', archive.read("OEBPS/cover.xhtml").decode("utf-8"))

    def test_the_package_rootfile_is_chosen_among_renditions(self):
        source = self.directory / "book.epub"
        write_epub(source, [("c0.xhtml", xhtml("<p>他走了。</p>"))], files=[("book.pdf", b"%PDF-1.4")])
        with zipfile.ZipFile(source) as archive:
            entries = {info.filename: archive.read(info) for info in archive.infolist()}
        entries["META-INF/container.xml"] = (
            b'<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0"><rootfiles>'
            b'<rootfile full-path="book.pdf" media-type="application/pdf"/>'
            b'<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
            b'</rootfiles></container>')
        with zipfile.ZipFile(source, "w") as archive:
            for name, data in entries.items():
                archive.writestr(name, data, compress_type=zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED)
        self.assertIn("他走了。", [unit.source for section in read_book(source).sections for unit in section])

    def test_a_gb_stylesheet_without_charset_is_written_as_utf8_with_a_bom(self):
        from ai_translator.styles import _horizontal_stylesheet
        css = 'p { font-family: "宋体"; } .x:before { content: "【注】"; }'.encode("gbk")
        written = _horizontal_stylesheet(css)
        self.assertTrue(written.startswith(b"\xef\xbb\xbf"))
        self.assertIn("【注】", written[3:].decode("utf-8"))
        self.assertNotIn("宋体", written[3:].decode("utf-8"))
        # A plain ASCII or UTF-8 stylesheet is left alone.
        self.assertEqual(_horizontal_stylesheet(b"p { color: red; }"), b"p { color: red; }")

    def test_a_legacy_code_page_name_in_an_fb2_zip_is_kept_byte_for_byte(self):
        source = self.directory / "book.fb2.zip"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("Kniga.fb2", FB2)
            archive.writestr("Opisa.txt", b"note")
        raw_book, raw_note = "Книга".encode("cp866"), "Описа".encode("cp866")
        source.write_bytes(source.read_bytes().replace(b"Kniga", raw_book).replace(b"Opisa", raw_note))
        book = read_book(source)
        translate_all(book)
        output = self.directory / "book.ru.fb2.zip"
        book.write(output)
        with zipfile.ZipFile(output) as archive:
            entries = archive.infolist()
        self.assertEqual([entry.orig_filename.encode("cp437") for entry in entries],
                         [raw_book + b".fb2", raw_note + b".txt"])
        self.assertFalse(any(entry.flag_bits & 0x800 for entry in entries))
        self.assertEqual([unit.source for section in read_book(output).sections for unit in section], [])


class PipelineEdgeTests(TestCase):
    def test_a_cut_moved_past_the_end_leaves_no_empty_piece(self):
        from ai_translator.pipeline import _split
        text = "甲" + "乙" * 401
        pieces = list(_split(text, 400, (text[0:10], text[5:402])))
        self.assertEqual("".join(pieces), text)
        self.assertTrue(all(pieces), pieces)
        self.assertEqual(list(_split("", 400)), [""])

    def test_proxy_and_certificate_settings_reach_the_cli_providers(self):
        from unittest.mock import patch

        from ai_translator.provider import _cli_environment
        names = ("ALL_PROXY", "NODE_EXTRA_CA_CERTS", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "NODE_USE_SYSTEM_CA")
        with patch.dict("os.environ", {name: "x" for name in names} | {"UNRELATED_SECRET": "y"}):
            environment = _cli_environment()
        self.assertTrue(set(names) <= environment.keys())
        self.assertNotIn("UNRELATED_SECRET", environment)

    def test_disk_errors_are_described_in_russian(self):
        import errno

        from ai_translator.errors import describe, os_error
        self.assertEqual(os_error(OSError(errno.ENOSPC, "No space left on device", "book.ru.epub")),
                         "на диске закончилось место: book.ru.epub")
        self.assertEqual(os_error(OSError(errno.EROFS, "Read-only file system")), "диск доступен только для чтения")
        busy = PermissionError(errno.EACCES, "Access is denied", "book.ru.epub")
        busy.winerror = 32
        self.assertEqual(os_error(busy), "файл открыт в другой программе: book.ru.epub")
        self.assertEqual(describe(ValueError("сбой")), "сбой")


class UndeclaredEncodingTests(TestCase):
    PAGE = ('<html xmlns="http://www.w3.org/1999/xhtml"><head><title>章</title></head>'
            '<body><p>{}</p></body></html>')

    def test_gb_and_big5_pages_without_any_declaration_are_read(self):
        from ai_translator.formats import _xml
        for encoding, text in (("gbk", "她轻轻地推开门。"), ("big5", "她輕輕地推開門。")):
            with self.subTest(encoding=encoding):
                tree = _xml(self.PAGE.format(text).encode(encoding), xhtml=True, name="p.xhtml")
                self.assertEqual(tree.getroot()[1][0].text, text)

    def test_a_stray_byte_is_a_markup_error_not_drm(self):
        import os

        from ai_translator.formats import _looks_binary, _xml
        data = self.PAGE.format("她轻轻地推开门。").encode().replace("推".encode(), b"\xcd\xc6", 1)
        with self.assertRaisesRegex(ValueError, "байты не соответствуют кодировке"):
            _xml(data, xhtml=True, name="p.xhtml")
        self.assertFalse(_looks_binary(data))
        self.assertTrue(_looks_binary(os.urandom(4096).replace(b"\x00", b"\x01")))

    def test_a_short_page_with_one_damaged_byte_stays_utf8(self):
        from ai_translator.formats import _looks_binary, _undeclared_gb
        page = '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>{}</p></body></html>'
        damaged = page.format("推开门").encode().replace("开".encode(), "开".encode()[:1] + b"A" + "开".encode()[2:])
        self.assertEqual(_undeclared_gb(damaged), damaged)
        self.assertFalse(_looks_binary(damaged))
        gb = page.format("她轻轻地推开门").encode("gbk")
        self.assertIn("推开门".encode(), _undeclared_gb(gb))
        self.assertEqual(_undeclared_gb(damaged), damaged)


class EnglishLeftoverTests(TestCase):
    def test_sqlite_errors_are_described_in_russian(self):
        import sqlite3

        from ai_translator.errors import describe
        self.assertEqual(describe(sqlite3.OperationalError("database is locked")),
                         "кеш занят другим запуском переводчика; дождитесь его окончания")
        self.assertEqual(describe(sqlite3.DatabaseError("database disk image is malformed")), "файл кеша повреждён")
        self.assertIn("ошибка базы кеша", describe(sqlite3.OperationalError("no such table: x")))

    def test_a_broken_chapter_file_is_described_in_russian(self):
        import tempfile
        from pathlib import Path

        from ai_translator.cli import _read_chapter_file
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "chapters.json")
            path.write_text("{", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, r"не является корректным JSON \(строка 1"):
                _read_chapter_file(path)
            path.write_bytes(b"\xff\xfe{}")
            with self.assertRaisesRegex(ValueError, "должен быть в кодировке UTF-8"):
                _read_chapter_file(path)


class Round8Tests(TestCase):
    def test_a_txt_cut_inside_its_last_character_is_read(self):
        import tempfile
        from pathlib import Path

        from ai_translator.txt_reading import read_txt_document
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "book.txt")
            text = "第一章\n她轻轻地推开门。\n" * 200
            path.write_bytes(text.encode()[:-2])
            document = read_txt_document(path)
            self.assertEqual(document.encoding, "utf-8")
            self.assertEqual("".join(document.lines), text[:-2])

    def test_a_txt_with_a_damaged_utf8_byte_says_so(self):
        import tempfile
        from pathlib import Path

        from ai_translator.txt_reading import read_txt_document
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "book.txt")
            data = ("第一章\n她轻轻地推开门。\n" * 200).encode()
            path.write_bytes(data[:500] + b"\xff" + data[500:1500])
            with self.assertRaisesRegex(ValueError, "похож на UTF-8, но повреждён: .* позиции 500"):
                read_txt_document(path)

    def test_a_chapter_file_may_start_with_a_bom(self):
        import json
        import tempfile
        from pathlib import Path

        from ai_translator.cli import _read_chapter_file
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "chapters.json")
            path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"version": 1, "chapters": [1]}).encode())
            try:
                _read_chapter_file(path)
            except ValueError as exc:
                self.assertNotIn("JSON", str(exc))

    def test_a_lone_surrogate_answer_is_sent_back_for_a_correction(self):
        from ai_translator.pipeline import _has_lone_surrogate
        self.assertTrue(_has_lone_surrogate({"entries": [{"zh": "\ud83d", "ru": "x"}]}))
        self.assertFalse(_has_lone_surrogate({"entries": [{"zh": "😀", "ru": "x"}]}))

    def test_a_fb2_zip_replaced_before_writing_is_not_published(self):
        import os
        import tempfile
        import zipfile
        from pathlib import Path

        from ai_translator.formats import read_book
        fb2 = ('<?xml version="1.0" encoding="utf-8"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
               '<body><section><p>她推开门。</p></section></body></FictionBook>').encode()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "book.fb2.zip")
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("book.fb2", fb2)
            book = read_book(path)
            with zipfile.ZipFile(path.with_name("other.zip"), "w") as archive:
                archive.writestr("Book (1).fb2", fb2)
            os.replace(path.with_name("other.zip"), path)
            with self.assertRaisesRegex(ValueError, "Исходный FB2.ZIP изменился"):
                book.write(Path(directory, "out.fb2.zip"))

    def test_a_publication_cleans_up_what_a_killed_run_left(self):
        import tempfile
        from pathlib import Path
        from unittest import mock

        from ai_translator import publication
        with tempfile.TemporaryDirectory() as directory:
            book, glossary = Path(directory, "book.ru.txt"), Path(directory, "book.glossary.json")
            outputs = [(book, lambda path: path.write_text("BOOK")), (glossary, lambda path: path.write_text("{}"))]
            unlink = Path.unlink

            def keep_journal(path, missing_ok=False):
                if not path.name.startswith(".ai-translator-transaction-"):
                    unlink(path, missing_ok=missing_ok)

            # The run dies after its markers are gone but before its journal is.
            with mock.patch.object(Path, "unlink", keep_journal):
                publication.write_outputs(outputs, True)
            stale = Path(directory, publication._temporary_prefix(book) + "abcd1234")
            stale.write_text("half")
            self.assertEqual(len(list(Path(directory).glob(".ai-translator-transaction-*"))), 1)
            publication.write_outputs(outputs, True)
            self.assertEqual(sorted(path.name for path in Path(directory).iterdir()), ["book.glossary.json", "book.ru.txt"])
