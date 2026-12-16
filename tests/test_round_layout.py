"""Round 22, approved on December 16: one book layout whatever the run mode. These change some saved answers."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from test_round_catalog import CONTAINER, package, page

from ai_translator.formats import read_book

FB2 = """<?xml version="1.0" encoding="utf-8"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink">
<description><title-info><book-title>石门</book-title><lang>zh</lang></title-info></description>
<body><section><title><p>第一章</p></title><p>哈利推开门<a l:href="#n1" type="note">[1]</a>。</p>
<section id="n1"><p>注释：这是一扇旧门。</p></section><p>赫敏笑了。</p></section>
<section><title><p>第二章</p></title><p>罗恩走进来。</p></section></body>
</FictionBook>
"""


class LayoutTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)

    def layout(self, path: Path, with_chapters: bool) -> list[list[str]]:
        return [[unit.source for unit in section] for section in read_book(path, with_chapters=with_chapters).sections]

    def test_fb2_notes_in_the_main_body_have_their_own_section_in_every_mode(self):
        book = self.directory / "book.fb2"
        book.write_text(FB2, encoding="utf-8")
        sequential = self.layout(book, False)
        self.assertEqual(sequential, self.layout(book, True))
        self.assertIn(["注释：这是一扇旧门。"], sequential)
        self.assertFalse(read_book(book, with_chapters=False).chapters)

    def test_a_txt_joined_from_files_finds_every_heading(self):
        book = self.directory / "book.txt"
        book.write_bytes("﻿第一章\n哈利推开门。\n".encode() + "﻿第二章\n赫敏笑了。\n".encode())
        parsed = read_book(book, with_chapters=True)
        self.assertEqual([chapter.title for chapter in parsed.chapters], ["第一章", "第二章"])
        self.assertNotIn("﻿", "".join(unit.source for section in parsed.sections for unit in section))

    def test_a_toc_anchor_inside_the_text_of_a_div_keeps_the_sentence_whole(self):
        items = ('<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
                 '<item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>')
        nav = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" '
               'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>目录</title></head><body><nav epub:type="toc">'
               '<ol><li><a href="a.xhtml#c1">开头</a></li><li><a href="a.xhtml#c2">继续</a></li><li><a href="a.xhtml#c3">后面</a></li></ol></nav></body></html>')
        body = ('<div><span id="c1"></span>哈利推开门。赫敏笑了。</div>'
                '<div>罗恩走进来，<span id="c2"></span>他们回家了。</div>'
                '<div><p>前面的段落。</p><span id="c3"></span><p>后面的段落。</p></div>')
        path = self.directory / "book.epub"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
            archive.writestr("META-INF/container.xml", CONTAINER)
            for name, text in {"content.opf": package(items, '<spine><itemref idref="nav"/><itemref idref="a"/></spine>'),
                               "nav.xhtml": nav, "a.xhtml": page(body)}.items():
                archive.writestr(f"OEBPS/{name}", text.encode())
        book = read_book(path, with_chapters=True)
        sources = [unit.source for section in book.sections for unit in section]
        last = book.chapters[-1]
        section, begin, end = last.spans[0]
        # An anchor between paragraphs of a container still starts the chapter where it stands.
        self.assertEqual([unit.source for unit in book.sections[section][begin:end]], ["后面的段落。"])
        self.assertTrue(any(source.startswith("罗恩走进来，") and source.endswith("他们回家了。") for source in sources))
        self.assertEqual(sources, [unit.source for section in read_book(path, with_chapters=False).sections
                                   for unit in section])
