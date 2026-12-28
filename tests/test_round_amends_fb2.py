"""FB2 books with the faults of the programs that made them, and the same books in an encoding other than the one they name."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from lxml import etree

from ai_translator.checking import read_paragraphs
from ai_translator.formats import read_book

HEAD = ('<?xml version="1.0" encoding="utf-8"?>\n<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink">'
        "<description><title-info><book-title>雪夜</book-title><lang>zh</lang></title-info></description>")
BODY = "<body><section><title><p>第一章 雪夜</p></title><p>他推开门，外面下着大雪。</p><p>她没有说话。</p></section></body>"
BOOK = f"{HEAD}{BODY}</FictionBook>"
LAST = "她没有说话。"


class AmendsFb2Tests(TestCase):
    def setUp(self) -> None:
        self.path = Path(self.enterContext(TemporaryDirectory())) / "book.fb2"

    def read(self, text: str, encoding: str = "utf-8") -> list[str]:
        self.path.write_bytes(text.encode(encoding))
        return [unit.source for section in read_book(self.path).sections for unit in section]

    def test_books_with_small_faults_open(self) -> None:
        for name, text in {
            "crossed": BOOK.replace("推开", "<strong>推<emphasis>开</strong></emphasis>"),
            "a prefix without a name": BOOK.replace(' xmlns:l="http://www.w3.org/1999/xlink"', "").replace("大雪。</p>", '大雪。<a l:href="#n1">[1]</a></p>'),
            "something after the end": BOOK + "\x00\x00\n<!-- x",
            "bare signs": BOOK.replace("大雪", "大 & 雪 < 3"),
        }.items():
            with self.subTest(name):
                self.assertIn(LAST, self.read(text))
                self.assertIn(LAST, [paragraph.text for paragraph in read_paragraphs(self.path)])
                read_book(self.path).write(output := self.path.with_name("out.fb2"))
                etree.parse(str(output))

    def test_the_first_line_may_name_another_encoding(self) -> None:
        for declared, real in (("windows-1251", "utf-8"), ("gb2312", "utf-8"), ("utf-8", "gb18030"), ("gb2312", "gb18030")):
            with self.subTest(declared=declared, real=real):
                self.assertIn(LAST, self.read(BOOK.replace("utf-8", declared), real))
                self.assertIn(LAST, [paragraph.text for paragraph in read_paragraphs(self.path)])

    def test_a_lost_word_or_a_book_cut_short_is_told(self) -> None:
        for name, text in {"cut short": BOOK[:-60], "a tag in the middle of the text": BOOK.replace("推开", "<strong>推<emphasis>开</strong></emphasis><x")}.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, "Не удалось разобрать FB2"):
                self.read(text)
