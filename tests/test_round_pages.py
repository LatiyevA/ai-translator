"""A TXT made from the pages of a PDF: the numbers and the headers of the pages are no part of the story."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import test_round_hard_wrap as wrapped
from lxml import etree

from ai_translator.formats import _join_cut_paragraphs, read_book
from ai_translator.pagination import without_pages


def pages(lines, size, number, header, feed):
    found = []
    for page, start in enumerate(range(0, len(lines), size), 1):
        part = [*([header, ""] if header else []), *lines[start:start + size], *(["", number.format(page)] if number else [])]
        found += [("\f" if feed and page > 1 else "") + part[0], *part[1:], *([] if feed else [""])]
    return found


class PagesTests(TestCase):
    def test_the_paragraphs_go_on_over_the_pages(self):
        paragraphs = wrapped.HardWrapTests().paragraphs(3)
        lines = wrapped.written(paragraphs, 30, "　　", 0, False, False).split("\n")
        with TemporaryDirectory() as folder:
            path = Path(folder, "book.txt")
            for number, header, feed in (("{}", None, False), ("- {} -", "雪夜", False), ("第{}页", "雪夜", True), ("{}/300", None, True),
                                         (None, "雪夜", True), (None, None, True)):
                with self.subTest(number=number, header=header, feed=feed):
                    path.write_text("\n".join(pages(lines, 25, number, header, feed)), encoding="utf-8")
                    book = read_book(path, with_chapters=True)
                    self.assertEqual([unit.source for unit in book.sections[0]], paragraphs)
                    self.assertEqual(len(book.chapters), 3)

    def test_an_epub_with_a_paragraph_for_every_line_of_the_pages(self):
        paragraphs = wrapped.HardWrapTests().paragraphs(3)
        lines = pages(wrapped.written(paragraphs, 30, "　　", 0, False, False).split("\n"), 25, "- {} -", "雪夜", False)
        root = etree.fromstring("<body>" + "\n".join(f"<p>{line}</p>" for line in lines) + "</body>")
        self.assertTrue(_join_cut_paragraphs(root))
        self.assertEqual([node.text.strip() for node in root if (node.text or "").strip()], paragraphs)

    def test_a_heading_that_every_page_repeats_stays_once(self):
        lines = ["　　他走了很久很久天色慢慢地暗了下来远处的山村里亮起了"] * 60
        text = pages(["第一章 初见", *lines], 10, "{}", "第一章 初见", False)[2:]
        self.assertEqual(without_pages(text).count("第一章 初见"), 1)

    def test_the_numbers_of_chapters_and_of_other_things_stay(self):
        story = ["他走了很久。", "天黑了。"] * 40
        for text in (
            [line for number in range(1, 9) for line in (str(number), *story)],
            [line for number in (3, 17, 5, 90, 41, 8) for line in ("他翻到", str(number), *story)],
            [line for number in range(1, 5) for line in ("他翻到", str(number), "页。")], story, [],
        ):
            self.assertIs(without_pages(text), text)
