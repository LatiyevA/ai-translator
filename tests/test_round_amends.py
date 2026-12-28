"""Pages of an EPUB with the small faults that every reader forgives, and the other faults, which are still told."""

import time
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from lxml import etree

from ai_translator.amends import open_preformatted, read_as_html, without_stray_signs
from ai_translator.checking import read_paragraphs
from ai_translator.formats import read_book
from test_fixes_formats import sources, translate_all, write_epub, xhtml

STORY = "<h1>第一章 雪夜</h1><p>他推开门，外面下着大雪。</p><p>她没有说话。</p>"
LINES = ["第一章 雪夜", "他推开门，外面下着大雪。", "她没有说话。"]


class AmendsTests(TestCase):
    def setUp(self) -> None:
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "book.epub"

    def read(self, page: str | bytes, **about: object) -> list[str]:
        write_epub(self.path, [("c0.xhtml", page)], nav_in_spine=False, **about)
        return [text for section in sources(read_book(self.path)) for text in section]

    def read_and_written(self) -> dict[str, bytes]:
        book = read_book(self.path)
        translate_all(book)
        book.write(output := self.path.with_name("out.epub"))
        with zipfile.ZipFile(output) as archive:
            return {name: archive.read(name) for name in archive.namelist()}

    def test_bare_signs_and_open_tags(self) -> None:
        for name, page in {
            "ampersand": xhtml(STORY.replace("她", "她 & 他 < 3 ")),
            "entity": xhtml(STORY.replace("她", "她&foo;")),
            "void": xhtml(STORY.replace("她", '她<br><img src="a.png" alt="">')),
            "control": xhtml(STORY.replace("她", "她\x0b&#x1F;")),
            "blank first": "\ufeff\n" + xhtml(STORY),
            "crossed": xhtml(STORY.replace("推开", "<b>推<i>开</b></i>")),
            "paragraphs left open": xhtml(STORY.replace("</p>", "")),
        }.items():
            with self.subTest(name):
                read = self.read(page)
                self.assertIn(LINES[0], read)
                self.assertTrue(any("没有说话" in text for text in read), read)
                self.assertIn(b"</html>", self.read_and_written()["OEBPS/c0.xhtml"])
                self.assertGreaterEqual(len(read_paragraphs(self.path)), 3)
        self.assertIn("她 & 他 < 3 没有说话。", self.read(xhtml(STORY.replace("她", "她 & 他 < 3 "))))

    def test_other_faults_are_told_as_before(self) -> None:
        for page in ("<html><p>雨</html>", b"\x00\x01\x02" * 9):
            with self.subTest(page), self.assertRaisesRegex(ValueError, "c0.xhtml"):
                self.read(page)
        self.assertIsNone(read_as_html("<html><body><p>雨<x".encode() + b"\xff</html>"))
        entity = b'<!DOCTYPE html SYSTEM "file:///x.dtd"><html>&local;</html>'
        self.assertEqual(entity, without_stray_signs(entity))
        script = b"<html><script><![CDATA[a && b < c]]></script><!-- a & b --><img src='a>b'/></html>"
        self.assertEqual(script, without_stray_signs(script))

    def test_links_in_other_letters_find_their_file(self) -> None:
        page = xhtml('<p><img src="images\\Pic.PNG" alt=""/>他推开门。</p><p><a href="C1.xhtml#x">下一章</a></p>')
        write_epub(self.path, [("c0.xhtml", page), ("c1.xhtml", xhtml(STORY))], names=["C0.XHTML", ".\\c1.xhtml"],
                   nav_in_spine=False, files=[("OEBPS/Images/pic.png", b"png")])
        read = [text for section in sources(read_book(self.path)) for text in section]
        self.assertIn("他推开门。", " ".join(read).replace("⟦A1⟧", ""))
        self.assertIn(LINES[1], read)
        written = self.read_and_written()
        self.assertIn(b'href="c0.xhtml"', written["OEBPS/content.opf"])
        self.assertIn(b'href="c1.xhtml"', written["OEBPS/content.opf"])
        self.assertIn(b'src="Images/pic.png"', written["OEBPS/c0.xhtml"])
        self.assertIn(b'href="c1.xhtml#x"', written["OEBPS/c0.xhtml"])

    def test_two_files_that_differ_in_letters_alone_are_not_guessed(self) -> None:
        write_epub(self.path, [("a.xhtml", xhtml(STORY)), ("A.xhtml", xhtml(STORY))], names=["a.XHTML", "A.xhtml"], nav_in_spine=False)
        with self.assertRaisesRegex(ValueError, "нет файла OEBPS/a.XHTML"):
            read_book(self.path)

    def test_a_story_in_one_preformatted_block(self) -> None:
        story = "第一章 雪夜\n　　他推开门，外面下着大雪。\n\n　　她没有说话。\n"
        read = self.read(xhtml(f"<pre class='t'>{story}</pre>"))
        self.assertEqual(LINES, [text for text in read if text in LINES])
        self.assertIn(b'<div class="t">', self.read_and_written()["OEBPS/c0.xhtml"])
        for kept in ("print(1)\nprint(2)\nprint(3)", "山\n  水\n    月", "一行。"):
            root = etree.fromstring(f"<body><pre>{kept}</pre></body>")
            self.assertFalse(open_preformatted(root))

    def test_hostile_pages_take_no_time(self) -> None:
        started = time.monotonic()
        for page in (b"<!--" * 100_000, b"-->" + b"<img '" * 100_000, b"&" * 300_000, b"<br " * 100_000, b"<![CDATA[" * 50_000 + b"]]>"):
            without_stray_signs(page)
            read_as_html(b"<body>" + page)
        self.assertLess(time.monotonic() - started, 10)
