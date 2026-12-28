"""Written pages: ">" in style sheets and scripts, font weights in the shorthand, pinyin tags, SVG typesetting."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import re
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import test_fixes_formats as books
from ai_translator.formats import read_book
from ai_translator.markup import _chinese_language
from ai_translator.styles import _horizontal_css

HAN_RUN = re.compile(r"[\u3400-\u9fff]+")


def translated(path: Path, output: Path) -> zipfile.ZipFile:
    book = read_book(path, with_chapters=True)
    for section in book.sections:
        for unit in section:
            unit.replace(HAN_RUN.sub("Рус", unit.source))
    book.write(output)
    return zipfile.ZipFile(output)


class OutputStyleTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def test_greater_than_in_style_and_script_stays_a_character(self):
        head = "<style>div > p { color: red }</style><script>if (a > b) {}</script>"
        path = self.directory / "book.epub"
        books.write_epub(path, [("c0.xhtml", books.xhtml("<div><p>你好。</p></div>", head=head))])
        with translated(path, self.directory / "out.epub") as archive:
            page = archive.read("OEBPS/c0.xhtml").decode()
        self.assertIn("<style>div > p { color: red }</style>", page)
        self.assertIn("<script>if (a > b) {}</script>", page)
        self.assertIn("Рус", page)

    def test_a_numeric_weight_in_the_font_shorthand_is_not_taken_for_the_size(self):
        self.assertEqual(_horizontal_css('p{font:normal 400 16px/1.5 "宋体"}'), "p{font:normal 400 16px/1.5 serif}")
        self.assertEqual(_horizontal_css("p{font: 700 1em 宋体}"), "p{font: 700 1em serif}")
        self.assertEqual(_horizontal_css("p{font:bold 0 宋体}"), "p{font:bold 0 serif}")

    def test_pinyin_is_not_relabelled_as_russian(self):
        self.assertFalse(_chinese_language("zh-Latn-pinyin"))
        self.assertFalse(_chinese_language("zh-Latn"))
        self.assertTrue(_chinese_language("zh-Hans-CN"))
        self.assertTrue(_chinese_language("zh_TW"))

    def test_svg_writing_mode_and_chinese_fonts_are_neutralised(self):
        inline = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 300"><text x="50" y="10" '
                  'writing-mode="tb-rl" font-family="SimSun">书名</text></svg><p>你好。</p>')
        path = self.directory / "book.epub"
        books.write_epub(path, [("c0.xhtml", books.xhtml(inline))])
        with translated(path, self.directory / "out.epub") as archive:
            page = archive.read("OEBPS/c0.xhtml").decode()
        self.assertIn('writing-mode="lr-tb"', page)
        self.assertIn('font-family="serif"', page)
