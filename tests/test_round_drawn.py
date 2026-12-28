"""Characters that a book has as pictures, since the fonts lack them."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import test_fixes_formats as books
from ai_translator.formats import read_book
from ai_translator.webpage import every_line, story_lines


class DrawnTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def texts(self, body: str) -> list[str]:
        path = self.folder / "book.epub"
        books.write_epub(path, [("c1.xhtml", books.xhtml(body))], nav_in_spine=False)
        return [unit.visible_text(unit.source) for section in read_book(path).sections for unit in section]

    def test_the_sentence_gets_its_word(self):
        texts = self.texts('<p>他拔出<img class="gaiji" src="g.png" alt="劍"/>来，笑了。</p><p><img src="g.png" alt="𨒪"/>字难认。</p>')
        self.assertIn("他拔出劍来，笑了。", texts)
        self.assertIn("𨒪字难认。", texts)
        self.assertNotIn("劍", texts)

    def test_pictures_stay_pictures(self):
        texts = self.texts('<p>她笑了<a href="#n"><img src="n.png" alt="註"/></a>。</p><p><img src="p.png" alt="雪"/></p>'
                           '<p>他走<img src="p.png" alt=""/>了。</p><p>看<img src="p.png" alt="雪夜山村"/>吧。</p>')
        for text in ("她笑了。", "雪", "他走了。", "看吧。", "雪夜山村"):
            self.assertIn(text, texts)

    def test_a_page_marks_the_place_of_an_unknown_one(self):
        page = self.folder / "a.html"
        page.write_text('<html><body><h1>第一章 初雪</h1><p>她推<img src="/x/1.png">门，拔出<img src="2.png" alt="劍">来。</p>'
                        '<p>外面下雪。<img src="snow.jpg"></p></body></html>', encoding="utf-8")
        for read in (every_line, story_lines):
            self.assertEqual(["第一章 初雪", "她推□门，拔出劍来。", "外面下雪。"], [line for line in read(page) if line])
