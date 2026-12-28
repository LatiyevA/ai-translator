"""Round 56: the contents, the NCX and the chapter heading show one translation of a title."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import itertools
import re
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.formats import read_book

CONTAINER = (b'<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
             b'<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
             b'</rootfiles></container>')
HAN_RUN = re.compile(r"[\u3400-\u9fff]+")


def page(body: str) -> str:
    return ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>章</title>'
            f"</head><body>{body}</body></html>")


def write_book(path: Path, headings: list[str], nav_labels: list[str], ncx_labels: list[str]) -> None:
    chapters = range(1, len(headings) + 1)
    manifest = ('<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
                '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
                + "".join(f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>' for i in chapters))
    spine = "".join(f'<itemref idref="c{i}"/>' for i in chapters)
    opf = ('<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
           'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">x'
           '</dc:identifier><dc:title>测试书</dc:title><dc:language>zh-CN</dc:language></metadata>'
           f'<manifest>{manifest}</manifest><spine toc="ncx">{spine}</spine></package>')
    nav = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" '
           'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>目录</title></head><body><nav epub:type="toc"><ol>'
           + "".join(f'<li><a href="c{i}.xhtml">{label}</a></li>' for i, label in zip(chapters, nav_labels))
           + "</ol></nav></body></html>")
    ncx = ('<?xml version="1.0" encoding="utf-8"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
           "<head/><docTitle><text>测试书</text></docTitle><navMap>"
           + "".join(f'<navPoint id="p{i}" playOrder="{i}"><navLabel><text>{label}</text></navLabel>'
                     f'<content src="c{i}.xhtml"/></navPoint>' for i, label in zip(chapters, ncx_labels))
           + "</navMap></ncx>")
    files = {"content.opf": opf, "nav.xhtml": nav, "toc.ncx": ncx}
    files.update({f"c{i}.xhtml": page(f"<h1>{heading}</h1><p>他来了。</p>") for i, heading in zip(chapters, headings)})
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(zipfile.ZipInfo("mimetype"), b"application/epub+zip")
        archive.writestr("META-INF/container.xml", CONTAINER)
        for name, data in files.items():
            archive.writestr("OEBPS/" + name, data.encode())


class TableTitleTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.directory / "book.epub"
        self.output = self.directory / "out.epub"

    def translate(self, order=None):
        """Each request words a title anew, as a model may; order says which sections are written first."""
        counter = itertools.count()
        book = read_book(self.source, with_chapters=True)
        sections = list(range(len(book.sections)))
        for index in (order(sections) if order else sections):
            for unit in book.sections[index]:
                unit.replace(HAN_RUN.sub(lambda _: f"Слово{next(counter)}", unit.source))
        book.write(self.output)
        archive = zipfile.ZipFile(self.output)
        self.addCleanup(archive.close)
        read = lambda name: archive.read(f"OEBPS/{name}").decode()  # noqa: E731
        headings = [re.findall(r"<h1>(.*?)</h1>", read(f"c{i}.xhtml"))[0] for i in range(1, 4)]
        return (headings, re.findall(r'<a [^>]*>(.*?)</a>', read("nav.xhtml")),
                re.findall(r"<text>(.*?)</text>", read("toc.ncx")),
                re.findall(r"<dc:title>(.*?)</dc:title>", read("content.opf")))

    def test_headings_with_a_line_break_or_a_span_give_their_words_to_both_tables(self):
        write_book(self.source, ["第一章 风起", "第二章<br/>云涌", '<span class="n">第三章</span> 雨落'],
                   ["第一章 风起", "第二章 云涌", '<span class="n">第三章</span> 雨落'], ["第一章 风起", "第二章 云涌", "第三章 雨落"])
        for order in (None, lambda sections: reversed(sections)):
            with self.subTest(reversed=order is not None):
                headings, nav, ncx, title = self.translate(order)
                words = [re.sub(r"<[^>]+>", " ", heading).split() for heading in headings]
                self.assertEqual([" ".join(w) for w in words], ncx[1:])
                self.assertEqual(nav[:2], ncx[1:3])
                self.assertEqual(re.sub(r"<[^>]+>", "", nav[2]), ncx[3])
                self.assertIn('<span class="n">', nav[2])
                self.assertEqual(ncx[0], title[0])

    def test_entries_of_the_two_tables_agree_without_a_heading(self):
        write_book(self.source, ["风起", "云涌", "雨落"], ["序章", "第二章 云涌", "尾声"], ["序章", "第二章 云涌", "尾声"])
        _, nav, ncx, _ = self.translate()
        self.assertEqual(nav, ncx[1:])
