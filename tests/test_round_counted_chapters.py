"""A TXT that counts its chapters without 第…章: 1、初见, 02 离别, （三）, 十二."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.formats import read_book, read_chapters
from ai_translator.txt_structure import _counted_titles, txt_auto_title, txt_auto_titles

TEXT = "　　他走了很久，天色慢慢暗了下来，远处的山村里亮起了一盏灯。\n" * 8
LIST = "他要带上：\n1、刀\n2、水\n3、火\n"


def book(*headings: str, before: str = "", inside: str = "") -> str:
    return before + "".join(f"{heading}\n\n{TEXT}{inside}\n" for heading in headings)


class CountedChapterTests(TestCase):
    def titles(self, text):
        path = Path(self.enterContext(TemporaryDirectory()), "book.txt")
        path.write_text(text, encoding="utf-8")
        chapters = [chapter.title for chapter in read_chapters(path, None)]
        self.assertEqual([chapter.title for chapter in read_book(path, with_chapters=True).chapters], chapters)
        return chapters

    def test_the_styles(self):
        for headings in (
            ["1、初见", "2、离别", "3、重逢"], ["1. 初见", "2. 离别", "3. 你是谁？"], ["01 初见", "02 离别", "03 重逢", "04 雨夜"], ["一、初见", "二、离别", "三、重逢"],
            ["（一）", "（二）", "（三）"], ["1", "2", "3"], ["☆、1、初见", "☆、2、离别", "☆、3、重逢"], ["0", "1", "2", "3"], ["一", "二", "三", "四"],
            ["1、初见", "2、离别", "3、重逢", "1、归来", "2、雪", "3、灯"],
        ):
            with self.subTest(headings):
                self.assertEqual(self.titles(book(*headings)), headings)

    def test_named_chapters_stand_between_them(self):
        self.assertEqual(self.titles(book("楔子", "1、初见", "2、离别", "3、重逢", "番外 小时候")), ["楔子", "1、初见", "2、离别", "3、重逢", "番外 小时候"])

    def test_a_list_inside_a_chapter_is_no_chapter(self):
        self.assertEqual(self.titles(book("1、初见", "2、离别", "3、重逢", inside=LIST)), ["1、初见", "2、离别", "3、重逢"])
        self.assertEqual(self.titles(book("第一章 初见", "第二章 离别", "第三章 重逢", inside=LIST)), ["第一章 初见", "第二章 离别", "第三章 重逢"])
        self.assertEqual(self.titles(TEXT + LIST * 3 + TEXT), [])

    def test_too_little_to_go_by(self):
        for text in (book("1、初见", "2、离别"), book("1、初见", "3、离别", "5、重逢"), book("1、初见", "2、离别", "3、重逢") + TEXT * 700, TEXT + "三\n" + TEXT):
            with self.subTest(text[:30]):
                self.assertEqual(_counted_titles(text.splitlines(keepends=True)), {})

    def test_more_headings_of_their_own_words(self):
        for line in ("大结局（上）", "最终章 告别", "第一话 开始", "第十折 风雪", "☆、第一章", "==第一章 初见==", "——第一章——", "VIP章节 第一章 初见", "完结感言", "间章 旧事"):
            with self.subTest(line):
                self.assertEqual(txt_auto_title(line), line)
        for line in ("第一幕，他没看懂", "第一话说得好", "大结局很好看", "最后一章他没看完", "——第一章里他才明白", "附录音一份", "跋山涉水", "结局已定", "外传他死了"):
            with self.subTest(line):
                self.assertIsNone(txt_auto_title(line))

    def test_the_editor_starts_from_the_same_headings(self):
        lines = book("1、初见", "2、离别", "3、重逢").splitlines(keepends=True)
        self.assertEqual(list(txt_auto_titles(lines).values()), ["1、初见", "2、离别", "3、重逢"])
