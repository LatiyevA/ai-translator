"""Round 173: a TXT with parts, volumes and chapters gives a book with three levels of headings."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from lxml import etree

from ai_translator.ebook import _fb2, novel, write_epub
from ai_translator.txt_structure import _txt_headings

MOMENT = datetime(2026, 1, 2, tzinfo=timezone.utc)
BOOK = """第一部 天下
第一卷 风起
第一章 雪
他走了。
第二章 雨
她笑了。
第二卷 山
卷首的话。
第三章 归
天亮了。
第二部 江湖
第三卷 海
第四章 船
他们走了。
第五章 岛
完。"""


def headings(text):
    lines = text.splitlines()
    return _txt_headings(lines, {index: index + 1 for index in range(len(lines))}, None)


def arranged(text):
    return novel([(line, line) for line in text.splitlines()], headings(text), "книга", MOMENT)


class PartTests(TestCase):
    def test_levels(self):
        for text, expected in (
            (BOOK, [1, 2, 3, 3, 2, 3, 1, 2, 3, 3]),
            ("第一卷 风\n第一章 雪\n第二卷 山\n第二章 雨", [1, 2, 1, 2]),
            # The second part of the story is no volume of the first one.
            ("第一卷 风\n第一章 雪\n第二部 山\n第二章 雨\n第三卷 海", [1, 2, 1, 2, 1]),
            ("第一卷 风\n第一部 山\n第一章 雪\n第二卷 海", [1, 1, 2, 1]),
            ("第一部\n第一卷\n第一集\n第一章", [1, 1, 1, 2]),
            ("第一章 雪\n第二章 雨", [2, 2]),
        ):
            with self.subTest(text=text):
                self.assertEqual([level for _, (level, _) in sorted(headings(text).items())], expected)

    def test_the_epub_nests_its_contents(self):
        with TemporaryDirectory() as directory:
            target = Path(directory, "книга.epub")
            write_epub(arranged(BOOK), target)
            with zipfile.ZipFile(target) as archive:
                nav = etree.fromstring(archive.read("OEBPS/nav.xhtml"))
                ncx = etree.fromstring(archive.read("OEBPS/toc.ncx"))
                pages = "".join(archive.read(name).decode() for name in sorted(archive.namelist()) if "/part" in name)

        def tree(items, children):
            return [(item[0].text or item[0][0].text, tree(children(item), children)) for item in items]

        shown = tree(nav.findall(".//{*}nav/{*}ol/{*}li"), lambda item: item.findall("{*}ol/{*}li"))
        self.assertEqual(shown, [
            ("第一部 天下", [("第一卷 风起", [("第一章 雪", []), ("第二章 雨", [])]), ("第二卷 山", [("第三章 归", [])])]),
            ("第二部 江湖", [("第三卷 海", [("第四章 船", []), ("第五章 岛", [])])])])
        self.assertEqual(tree(ncx.findall(".//{*}navMap/{*}navPoint"), lambda item: item.findall("{*}navPoint")), shown)
        self.assertEqual(ncx.find(".//{*}meta[@name='dtb:depth']").get("content"), "3")
        self.assertIn("<h3>第一章 雪</h3>", pages)

    def test_the_fb2_nests_its_sections(self):
        body = etree.parse(BytesIO(_fb2(arranged(BOOK)))).find("{*}body")
        parts = body.findall("{*}section")
        self.assertEqual([len(part.findall("{*}section")) for part in parts], [2, 1])
        # The words before the third chapter have a section of their own.
        self.assertEqual([section.findtext("{*}title/{*}p") for section in parts[0].findall("{*}section")[1].findall("{*}section")],
                         [None, "第三章 归"])
        for section in body.iter("{*}section"):
            kinds = {etree.QName(child).localname for child in section} - {"title"}
            self.assertTrue(kinds == {"section"} or kinds and "section" not in kinds, kinds)
