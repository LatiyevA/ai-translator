"""Headings that share a line with the story, or stand after the name of the book."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.formats import read_book

LINE = "他走了很久，天色慢慢暗了下来。"


class HeadingsApartTests(TestCase):
    def read(self, text):
        path = Path(self.enterContext(TemporaryDirectory()), "book.txt")
        path.write_text(text, encoding="utf-8", newline="")
        book = read_book(path, with_chapters=True)
        return [chapter.title for chapter in book.chapters], [unit.source for unit in book.sections[0]]

    def test_a_heading_gets_a_line_of_its_own(self):
        for pattern, heading in (
            ("第{}章 初见　　" + LINE + "\r\n　　她来了。\r\n", "第{}章 初见"), ("第{}章　　初见　　" + LINE + "\n她来了。\n", "第{}章　　初见"),
            ("第{}章　　" + LINE + "\n她来了。\n", "第{}章"), ("　　第{}章 初见    " + LINE + "\n她来了。\n", "第{}章 初见"),
        ):
            with self.subTest(pattern):
                chapters, sources = self.read("".join(map(pattern.format, range(1, 6))))
                self.assertEqual(chapters, [heading.format(number) for number in range(1, 6)])
                self.assertEqual(sources[:3], [heading.format(1), LINE, "她来了。"])

    def test_a_heading_after_the_end_of_a_chapter(self):
        for gap in ("　　", " ", ""):
            with self.subTest(gap=gap):
                chapters, sources = self.read("第1章 初见\n" + "".join(f"　　{LINE}{gap}第{number}章 离别\n　　天黑了。\n" for number in range(2, 7)))
                self.assertEqual(chapters, ["第1章 初见", *(f"第{number}章 离别" for number in range(2, 7))])
                self.assertEqual(sources[:4], ["第1章 初见", LINE, "第2章 离别", "天黑了。"])

    def test_the_name_of_the_book_before_every_heading(self):
        for name in ("雪夜 ", "《雪夜》", "雪夜_"):
            with self.subTest(name):
                chapters, _ = self.read("".join(f"{name}第{number}章 初见\n　　{LINE}\n" for number in range(1, 5)))
                self.assertEqual(chapters, [f"{name}第{number}章 初见" for number in range(1, 5)])

    def test_the_story_may_speak_of_chapters(self):
        lines = [f"他翻开书，读起了第{number}章。" for number in range(1, 9)] + [f"“你看。”她指着第{number}章 说。" for number in range(1, 9)]
        self.assertEqual(self.read("\n".join(lines)), ([], lines))
        lines = ["第一章　　初见", "第二章　　离别", "第三章　　重逢", LINE]
        self.assertEqual(self.read("\n".join(lines))[1], lines)
