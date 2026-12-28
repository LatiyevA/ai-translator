"""A text copied from a page with all its paragraphs in one line, each still with its indent."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.formats import read_book

TEXT = "他走了很久，天色慢慢暗了下来，远处的山村里亮起了一盏灯。"


class RunTogetherTests(TestCase):
    def book(self, text):
        path = Path(self.enterContext(TemporaryDirectory()), "book.txt")
        path.write_text(text, encoding="utf-8", newline="")
        return read_book(path, with_chapters=True), path.with_name("out.txt")

    def test_the_paragraphs_come_apart(self):
        for indent in ("　　", "\u00a0\u00a0\u00a0\u00a0", "    ", "　　　　"):
            with self.subTest(indent=indent):
                book, target = self.book(f"第一章　　初见{indent}{indent.join([TEXT] * 4)}{indent}第二章 离别{indent}{indent.join([TEXT] * 4)}\r\n")
                self.assertEqual([unit.source for unit in book.sections[0]], ["第一章　　初见", *[TEXT] * 4, "第二章 离别", *[TEXT] * 4])
                self.assertEqual([chapter.unit_count for chapter in book.chapters], [5, 5])
                book.write(target)
                self.assertEqual(target.read_bytes().decode().split("\r\n"), ["第一章　　初见", *[indent + TEXT] * 4, f"{indent}第二章 离别", *[indent + TEXT] * 4, ""])

    def test_other_long_lines_stay(self):
        for line in (TEXT * 20, f"　　{TEXT * 20}", f"{TEXT * 10}　　{TEXT * 10}", "　".join([TEXT] * 20), "甲　　乙　　丙　　丁　　戊"):
            with self.subTest(line[:40]):
                book, _ = self.book(f"{line}\n")
                self.assertEqual([unit.source for unit in book.sections[0]], [line.strip()])
