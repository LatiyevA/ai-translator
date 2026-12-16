"""Regression tests for the format fixes of the December 16 review round."""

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
