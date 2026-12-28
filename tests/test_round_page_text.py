"""A TXT that keeps the tags, the &nbsp; or the invisible characters of the page it was saved from."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from lxml import etree

from ai_translator.formats import _xml_units, read_book
from ai_translator.txt_reading import _from_page

WANTED = ["第一章 初见", "他走了。“走吧。”", "她来了。", "第二章 离别", "天黑了。"]


class PageTextTests(TestCase):
    def test_every_paragraph_is_a_line(self):
        for name, text in (
            ("breaks", "第一章 初见<br/><br/>　　他走了。“走吧。”<br/><br/>　　她来了。<br/>第二章 离别<br/>天黑了。"),
            ("breaks and lines", "第一章 初见<br>\r\n　　他走了。“走吧。”<BR />\r\n　　她来了。<br>\r\n第二章 离别<br>\r\n天黑了。\r\n"),
            ("paragraphs", '<h2>第一章 初见</h2><p class="a">他走了。<span>“走吧。”</span></p>\n<p>她来了。</p>\n<h2>第二章 离别</h2>\n<div><p>天黑了。</p></div>'),
            ("signs", "第一章 初见\n&nbsp;&nbsp;&nbsp;&nbsp;他走了。&ldquo;走吧。&rdquo;\n&nbsp;&nbsp;她来了。\n第二章 离别\n天黑了。"),
            ("written breaks", "第一章 初见\\n\\n　　他走了。“走吧。”\\r\\n她来了。\\n第二章 离别\\n天黑了。"),
            ("invisible", "第一章 初见\n他\u200b走\ufeff了。“走\u200c吧。”\n\u200b\n她\u00ad来了。\n第\u2060二章 离别\n天黑了。"),
        ):
            with self.subTest(name), TemporaryDirectory() as folder:
                path = Path(folder, "book.txt")
                path.write_bytes(text.encode())
                book = read_book(path, with_chapters=True)
                self.assertEqual([unit.source for unit in book.sections[0]], WANTED)
                self.assertEqual([chapter.title for chapter in book.chapters], [WANTED[0], WANTED[3]])
                book.write(path.with_name("out.txt"))
                written = path.with_name("out.txt").read_bytes().decode()
                self.assertNotIn("<", written)
                self.assertEqual("\r\n" in text, "\r\n" in written)
                self.assertEqual([line.strip() for line in written.splitlines() if line.strip()], WANTED)

    def test_a_few_signs_of_a_program_stay(self):
        for text in ("他写下 <br> 和 &nbsp; 两个标记。", "路径是 C:\\new\\name\\n。\n他走了。", "他<笑>了。<笑><笑><笑>", "R&D&B&nbs", "家👨\u200d👩\u200d👧"):
            self.assertEqual(_from_page(text), text)

    def test_a_space_after_every_character_goes(self):
        line = "他走了很久，天黑了。“谁？”她问。"
        for space in (" ", "\u00a0"):
            self.assertEqual(_from_page(f"　　{space.join(line)}\n" * 3), f"　　{line}\n" * 3)
        kept = "　　李梅 王芳 张伟 走了，他们三个人都没有回头。\n" * 20
        self.assertEqual(_from_page(kept), kept)

    def test_long_runs_of_spaces_take_no_time(self):
        started = time.monotonic()
        _from_page(" " * 200_000 + "<br><br><br>" + " " * 200_000 + "&" * 100_000)
        self.assertLess(time.monotonic() - started, 5)

    def test_a_name_in_an_epub_is_whole(self):
        root = etree.fromstring('<body xmlns="http://www.w3.org/1999/xhtml"><p>林\u200b凡<b>\u200b</b>走了。</p></body>')
        self.assertEqual([unit.source for unit in _xml_units([root], xhtml=True)], ["林凡⟦A1⟧走了。"])

    def test_a_long_line_of_blanks_takes_no_time(self):
        started = time.monotonic()
        with TemporaryDirectory() as folder:
            path = Path(folder, "book.txt")
            for blank in (" ", "\f", "\u3000", "\u00a0"):
                path.write_text(f"第1章 {blank * 60_000}x\n　　{blank * 60_000}第2章 雪\n", encoding="utf-8")
                read_book(path, with_chapters=True)
        self.assertLess(time.monotonic() - started, 5)
