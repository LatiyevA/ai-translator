"""Regression tests for the chapter catalog fixes approved on December 16: these change saved chapter choices."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.formats import read_book
from ai_translator.txt_structure import txt_auto_title

CONTAINER = (b'<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
             b'<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
             b'</rootfiles></container>')


def package(manifest: str, spine: str, version: str = "3.0") -> str:
    return (f'<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="{version}" '
            'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">x'
            '</dc:identifier><dc:title>测试书</dc:title><dc:language>zh</dc:language></metadata>'
            f'<manifest>{manifest}</manifest>{spine}</package>')


def page(body: str) -> str:
    return ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>页</title>'
            f'</head><body>{body}</body></html>')


NCX = ('<?xml version="1.0" encoding="utf-8"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
       '<head/><docTitle><text>测试书</text></docTitle><navMap>'
       '<navPoint id="p1"><navLabel><text>第一章 开始</text></navLabel><content src="ch1.xhtml"/></navPoint>'
       '<navPoint id="p2"><navLabel><text>第二章 继续</text></navLabel><content src="ch2.xhtml"/></navPoint>'
       '</navMap></ncx>')
NCX_ITEMS = ('<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
             '<item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
             '<item id="c2" href="ch2.xhtml" media-type="application/xhtml+xml"/>')


def chapter_page(title: str) -> str:
    return page(f'<div><p class="info">本章字数：3000</p><h2>{title}</h2><p>正文内容。</p></div>')


class CatalogTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def epub(self, files: dict[str, str]) -> Path:
        path = self.directory / "book.epub"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
            archive.writestr("META-INF/container.xml", CONTAINER)
            for name, text in files.items():
                archive.writestr(f"OEBPS/{name}", text.encode())
        return path

    def titles(self, path: Path) -> list[str]:
        return [chapter.title for chapter in read_book(path, with_chapters=True).chapters]

    def test_a_toc_entry_for_the_page_is_not_listed_again_for_its_heading(self):
        book = self.epub({"content.opf": package(NCX_ITEMS, '<spine toc="ncx"><itemref idref="c1"/><itemref idref="c2"/></spine>', "2.0"),
                          "toc.ncx": NCX, "ch1.xhtml": chapter_page("第一章 开始"), "ch2.xhtml": chapter_page("第二章 继续")})
        self.assertEqual(self.titles(book), ["第一章 开始", "第二章 继续"])

    def test_an_ncx_without_spine_toc_still_names_the_chapters(self):
        book = self.epub({"content.opf": package(NCX_ITEMS, '<spine><itemref idref="c1"/><itemref idref="c2"/></spine>', "2.0"),
                          "toc.ncx": NCX, "ch1.xhtml": page("<p>他来了。</p>"), "ch2.xhtml": page("<p>她走了。</p>")})
        self.assertEqual(self.titles(book), ["第一章 开始", "第二章 继续"])

    def test_more_txt_headings_are_recognised(self):
        for line in ("正文 第1章 开始", "【第一章】开始", "序言", "前言", "引言", "上卷", "完本感言", "内容简介"):
            with self.subTest(line=line):
                self.assertEqual(txt_auto_title(line), line)
        for line in ("第三章里他才明白一切。", "第二天他起床了", "序言写得很长，他读了很久。"):
            with self.subTest(line=line):
                self.assertIsNone(txt_auto_title(line))

    def test_an_anchor_inside_a_paragraph_does_not_cut_it(self):
        items = ('<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
                 '<item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/>')
        nav = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" '
               'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>目录</title></head><body><nav epub:type="toc">'
               '<ol><li>第一卷<ol><li><a href="ch1.xhtml#a1">第一章 开始</a></li><li><a href="ch1.xhtml#a2">他说</a></li>'
               '</ol></li></ol></nav></body></html>')
        body = ('<p>前面的段落内容。</p><p>他说了一句话<a id="a1"></a>然后离开了。</p><h2>第一章 开始</h2><p>正文。</p>'
                '<p>她笑了<span id="a2">一下</span>，转身走了。</p><p>结尾。</p>')
        book = read_book(self.epub({"content.opf": package(items, '<spine><itemref idref="c1"/></spine>'),
                                    "nav.xhtml": nav, "ch1.xhtml": page(body)}), with_chapters=True)
        sources = [unit.source for section in book.sections for unit in section]
        self.assertIn("她笑了⟦A1⟧一下⟦A2⟧，转身走了。", sources)
        self.assertTrue(any(source.startswith("他说了一句话") and source.endswith("然后离开了。") for source in sources))
        self.assertEqual([chapter.title for chapter in book.chapters], ["Начало книги", "第一章 开始", "他说"])
        # The bare volume label in the table of contents is translated too.
        self.assertIn("第一卷", sources)

    def test_inline_anchors_keep_their_own_heading_when_titles_repeat(self):
        items = ('<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
                 '<item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/>')
        nav = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" '
               'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>目录</title></head><body><nav epub:type="toc">'
               '<ol><li><a href="ch1.xhtml#a1">番外</a></li><li><a href="ch1.xhtml#a2">番外</a></li></ol>'
               '</nav></body></html>')
        body = ('<h2>番外</h2><p>第一段<a id="a1"></a>内容。</p><p>正文一。</p>'
                '<h2>番外</h2><p>第二段<a id="a2"></a>内容。</p><p>正文二。</p>')
        path = self.epub({"content.opf": package(items, '<spine><itemref idref="c1"/></spine>'),
                          "nav.xhtml": nav, "ch1.xhtml": page(body)})
        book = read_book(path, with_chapters=True)
        self.assertEqual([chapter.title for chapter in book.chapters], ["番外", "番外"])
        from lxml import etree

        from ai_translator.formats import _epub_block_target
        root = etree.fromstring(page(body).encode())
        first, second = root.iter("{*}h2")
        self.assertIs(_epub_block_target(root, root.find(".//{*}a[@id='a2']"), "番外"), second)
        self.assertIs(_epub_block_target(root, root.find(".//{*}a[@id='a1']"), "番外"), first)
