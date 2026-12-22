"""Block boundaries the readers missed: the date under an FB2 poem, <center> and <hr> in EPUB chapters."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import test_fixes_formats as books
from ai_translator.formats import read_book

POEM = ('<?xml version="1.0" encoding="utf-8"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
        '<description><title-info><book-title>书</book-title><lang>zh</lang></title-info></description>'
        '<body><section><poem><stanza><v>床前明月光，</v><v>疑是地上霜。</v></stanza>'
        '<text-author>李白</text-author><date>七二六年</date></poem>'
        '<cite><p>引文一。</p><text-author>某人</text-author></cite><p>他来了。</p></section></body></FictionBook>')


class BoundaryTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))

    def test_the_date_of_an_fb2_poem_is_a_unit_of_its_own(self):
        path = self.directory / "poem.fb2"
        path.write_text(POEM, encoding="utf-8")
        units = [unit.source for section in read_book(path).sections for unit in section]
        self.assertEqual(units, ["书", "床前明月光，", "疑是地上霜。", "李白", "七二六年", "引文一。", "某人", "他来了。"])

    def test_center_and_a_rule_part_the_lines_of_an_epub_chapter(self):
        path = self.directory / "book.epub"
        body = ('<center>第一章 开始</center><div>上一段。<hr/>下一段。</div>'
                '<p>正文<cite>《红楼梦》</cite>一句。</p>')
        books.write_epub(path, [("c1.xhtml", books.xhtml(body))], nav_in_spine=False)
        units = [unit.source for section in read_book(path).sections for unit in section]
        self.assertIn("第一章 开始", units)
        self.assertIn("上一段。", units)
        self.assertIn("下一段。", units)
        self.assertIn("正文⟦A1⟧《红楼梦》⟦A2⟧一句。", units)
        book = read_book(path)
        books.translate_all(book)
        book.write(self.directory / "out.epub")
        written = read_book(self.directory / "out.epub")
        self.assertFalse(any(books.has_han(unit.source) for section in written.sections for unit in section
                             if unit.source != "章"))
