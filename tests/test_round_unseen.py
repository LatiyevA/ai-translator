"""Hidden words against copying are no part of the story."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import test_fixes_formats as books
from ai_translator.formats import read_book
from ai_translator.webpage import story_lines

BODY = ('<p>他来<span style="display:none">本书来自某某网</span>了。</p><p style="display: none;">最新章节请到某某网。</p>'
        '<p>他<span style="font-size:0">盗版可耻</span>走了。</p><p>她<span style="visibility:hidden">盗版</span>笑了。</p>'
        '<p>她<span hidden="hidden">盗版</span>坐下，看着外面的大雪，一句话也没有说。</p>')
STORY = ["他来了。", "他走了。", "她笑了。", "她坐下，看着外面的大雪，一句话也没有说。"]


class UnseenTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def texts(self, body: str) -> list[str]:
        path = self.folder / "book.epub"
        books.write_epub(path, [("c1.xhtml", books.xhtml(body))], nav_in_spine=False)
        return [unit.visible_text(unit.source) for section in read_book(path).sections for unit in section]

    def page(self, body: str, css: str = "") -> list[str]:
        path = self.folder / "a.html"
        path.write_text(f"<html><head><style>{css}</style></head><body><div><h1>第一章 初雪</h1>{body}</div></body></html>", encoding="utf-8")
        return story_lines(path)

    def test_hidden_words_go(self):
        texts = self.texts(BODY)
        self.assertEqual(STORY, [text for text in texts if text in STORY])
        self.assertFalse([text for text in texts if "某某网" in text or "盗版" in text])
        self.assertEqual(["第一章 初雪", *STORY], self.page(BODY))

    def test_classes_of_the_page_and_not_of_paper(self):
        body = '<p>他<i class="x jam">盗版</i>来了，又<b class="ink">慢慢</b>走了，外面还下着大雪。</p>'
        css = "/* .ink{display:none} */ span.jam, i.jam { color: red; display: none } @media print { .ink { display: none } } .ink{font-size:0.9em}"
        self.assertEqual(["第一章 初雪", "他来了，又慢慢走了，外面还下着大雪。"], self.page(body, css))

    def test_notes_headings_and_a_story_shown_by_a_script_stay(self):
        texts = self.texts('<h1 style="display:none">第一章 初雪</h1><p>他来了，外面还下着大雪，山路上没有一个人。</p><aside hidden="hidden" id="n1"><p>注释。</p></aside>')
        self.assertIn("第一章 初雪", texts)
        self.assertIn("注释。", texts)
        self.assertEqual(["第一章 初雪", "他来了，外面还下着大雪。"], self.page('<div style="display:none"><p>他来了，外面还下着大雪。</p></div>'))
