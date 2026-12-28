"""Sentences that a converter has cut into pieces of one look, and pages of plain text."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import test_fixes_formats as books
from ai_translator.formats import read_book
from ai_translator.markup import laid_out
from ai_translator.webpage import story_lines


class SameLettersTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def texts(self, body: str) -> list[str]:
        path = self.folder / "book.epub"
        books.write_epub(path, [("c1.xhtml", books.xhtml(body))], nav_in_spine=False)
        return [unit.source for section in read_book(path).sections for unit in section]

    def test_pieces_of_one_look_are_one_sentence(self):
        texts = self.texts('<p><span class="c3">他</span><span class="c3">来</span><span class="c3">了<b>吗</b>？</span></p>'
                           '<p>她<span>走</span>了<font><i>。</i></font></p><p><b>雪</b><b>停</b><b>了。</b></p>')
        self.assertIn("他来了⟦A1⟧吗⟦A2⟧？", texts)
        self.assertIn("她走了⟦A1⟧。", texts)
        self.assertIn("雪停了。", texts)

    def test_an_fb2_has_them_too(self):
        path = self.folder / "a.fb2"
        path.write_text('<?xml version="1.0" encoding="utf-8"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" xmlns:l="http://www.w3.org/1999/xlink"><body><section>'
                        '<p><emphasis>他</emphasis><emphasis>来了</emphasis>。</p><p><style name="a">他</style><style name="a">走了</style><style name="b">。</style></p>'
                        '<p>他拔出<image l:href="#g" alt="劍"/>来。</p></section></body></FictionBook>', encoding="utf-8")
        self.assertEqual(["他来了⟦A1⟧。", "他走了⟦A1⟧。", "他拔出劍来。"], [unit.source for section in read_book(path).sections for unit in section])

    def test_other_pieces_stay(self):
        texts = self.texts('<style>.line{display:block}</style><p><span class="a">他</span><span class="b">来了。</span></p>'
                           '<p><span class="line">白日依山尽</span><span class="line">黄河入海流</span></p>'
                           '<p><span class="a">雪</span><span class="a" id="x">停了。</span></p>')
        for text in ("他⟦A1⟧来了。", "白日依山尽⟦A1⟧黄河入海流", "雪⟦A1⟧停了。"):
            self.assertIn(text, texts)
        self.assertEqual({"line", "x"}, laid_out(".line { color:red; display:block } b{} .x{float : left} .y{color:red}"))
        self.assertEqual({"<span>"}, laid_out(".t span { color:red } .span{} #font{}"))

    def test_a_long_paragraph_of_pieces_is_quick(self):
        started = time.monotonic()
        self.assertIn("他来了。" * 5000, self.texts("<p>" + '<span class="c">他来了。</span>' * 5000 + "</p>"))
        self.assertLess(time.monotonic() - started, 5)

    def test_a_page_of_plain_text_keeps_its_lines(self):
        page = self.folder / "a.html"
        page.write_text("<html><body><pre>第一章 初雪\n\n　　他来了。\n　　<b>她</b>走了，\n<i>雪</i>停了。</pre></body></html>", encoding="utf-8")
        self.assertEqual(["第一章 初雪", "他来了。", "她走了，", "雪停了。"], story_lines(page))
        page.write_text("<html><body><div><h1>第一章 初雪</h1><p>他说<q>走吧</q>。\n雪停了。</p></div></body></html>", encoding="utf-8")
        self.assertEqual(["第一章 初雪", "他说“走吧”。 雪停了。"], story_lines(page))
