"""An EPUB whose paragraphs are parted by <br/> alone, as pages of web novels are."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import zipfile

from ai_translator.formats import read_book
from test_fixes_formats import write_epub, xhtml

LINE = "他走了很久，天色慢慢暗了下来，远处的山村里亮起了一盏灯。"
OTHER = "“你来了？”她放下手里的书，慢慢地站了起来。"


class LineBreakTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def units(self, body):
        source = self.folder / "book.epub"
        write_epub(source, [("c0.xhtml", xhtml(f"<h1>第1章 标题</h1>{body}"))])
        book = read_book(source, with_chapters=True)
        self.assertEqual([[unit.source for unit in section] for section in read_book(source).sections], [[unit.source for unit in section] for section in book.sections])
        return book, [unit for unit in book.sections[2] if unit.source not in ("章", "第1章 标题")]

    def test_every_paragraph_is_a_block(self):
        for body in (
            f"<div>　　{LINE}<br/>　　{OTHER}<br/>　　{LINE}</div>", f"<p>{LINE}<br/><br/>{OTHER}<br/>\n<br/>{LINE}</p>",
            f"<div>\u00a0\u00a0\u00a0\u00a0{LINE}<br/>\n\u00a0\u00a0\u00a0\u00a0{OTHER}<br/>\n\u00a0\u00a0\u00a0\u00a0{LINE}<br/></div>",
            f"<div><span>{LINE}<br/><br/>{OTHER}<br/><br/>{LINE}</span></div>", f"<div>{LINE}<br/><br/><b>{OTHER}</b><br/><br/>{LINE}</div>",
        ):
            with self.subTest(body[:40]):
                sources = [unit.visible_text(unit.source).strip() for unit in self.units(body)[1]]
                self.assertEqual(sources, [LINE, OTHER, LINE])
        self.assertEqual(len(self.units(f"<div>{'<br/>'.join([LINE, OTHER] * 3)}</div>")[1]), 6)

    def test_a_poem_an_address_and_a_heading_stay_whole(self):
        for body in ("<p>床前明月光，<br/>疑是地上霜。<br/>举头望明月，<br/>低头思故乡。</p>", f"<p>{LINE}<br/>{OTHER}</p>", "<h2>上卷<br/><br/>风起</h2>",
                     "<p>他说。<br/>她说。<br/>你说。<br/>我说。</p>"):
            with self.subTest(body):
                self.assertEqual(len(self.units(body)[1]), 1)

    def test_the_book_keeps_its_breaks(self):
        book, units = self.units(f"<div>　　{LINE}<br/>　　<b>{OTHER}</b><br/><br/>　　{LINE}</div>")
        for show in (False, True):
            if show:
                book, units = self.units(f"<div>　　{LINE}<br/>　　<b>{OTHER}</b><br/><br/>　　{LINE}</div>")
            for number, unit in enumerate(units, 1):
                if show:
                    unit.show_original()
                markers = sorted(unit.markup_markers)
                unit.replace(f"{markers[0]}Раз {number}{markers[1]}" if markers else f"Раз {number}")
            target = self.folder / f"out{show}.epub"
            book.write(target)
            with zipfile.ZipFile(target) as archive:
                page = archive.read("OEBPS/c0.xhtml").decode()

            def chinese(text, show=show):
                return f'<br/><span xml:lang="zh" lang="zh" style="opacity: 0.65">{text}</span>' if show else ""

            self.assertIn(f"<div>　　Раз 1{chinese(LINE)}<br/>　　<b>Раз 2</b>{chinese(OTHER)}<br/><br/>　　Раз 3{chinese(LINE)}</div>", page)
