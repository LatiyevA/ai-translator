"""Round 47: a translated book drops Chinese fonts in the font shorthand and <font face>, keeps styles aimed at the
Chinese language, says Russian in Content-Language, and an FB2 names its source language."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from lxml import etree

from ai_translator.formats import read_book
from ai_translator.styles import _horizontal_css

from test_fixes_formats import translate_all, write_epub, xhtml

FB2 = "http://www.gribuser.ru/xml/fictionbook/2.0"


class WrittenLanguageTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def test_the_font_shorthand_drops_chinese_system_fonts(self):
        self.assertEqual(_horizontal_css('p { font: 1em/1.5 "Microsoft YaHei"; }'), "p { font: 1em/1.5 sans-serif; }")
        self.assertEqual(_horizontal_css("h1 { font: bold 2em 宋体; }"), "h1 { font: bold 2em serif; }")
        self.assertEqual(_horizontal_css("p{font: italic small-caps 12px Georgia, SimSun}"),
                         "p{font: italic small-caps 12px Georgia}")
        for kept in ("p{font: caption}", "p{font: 12px Georgia}", "@font-face{font-family: SimSun; src: url(a.ttf)}"):
            self.assertEqual(_horizontal_css(kept), kept)

    def test_styles_aimed_at_chinese_follow_the_page_to_russian(self):
        self.assertEqual(_horizontal_css('html:lang(zh) p{a:b} :lang("zh-CN"){} :lang(en){}'),
                         'html:lang(ru) p{a:b} :lang("ru"){} :lang(en){}')
        self.assertEqual(_horizontal_css('[lang|="zh"]{} [lang="zh-CN" i]{} [xml|lang="zh"]{} [lang="en"]{}'),
                         '[lang|="ru"]{} [lang="ru" i]{} [xml|lang="ru"]{} [lang="en"]{}')

    def test_an_epub_page_says_russian_and_its_old_fonts_are_gone(self):
        source = self.directory / "b.epub"
        page = xhtml('<p><font face="宋体">雨停了。</font></p>',
                     head='<meta http-equiv="Content-Language" content="zh-CN"/><meta name="language" content="zh"/>'
                          '<style>h1 { font: bold 2em 宋体; }</style>')
        write_epub(source, [("c0.xhtml", page)],
                   manifest='<item id="css" href="style.css" media-type="text/css"/>',
                   files=[("OEBPS/style.css", b'html:lang(zh) p { text-indent: 2em; font: 1em SimSun }')])
        book = read_book(source)
        translate_all(book)
        output = self.directory / "b.ru.epub"
        book.write(output)
        with zipfile.ZipFile(output) as archive:
            root = etree.fromstring(archive.read("OEBPS/c0.xhtml"))
            css = archive.read("OEBPS/style.css").decode("utf-8")
        metas = {(meta.get("http-equiv") or meta.get("name")): meta.get("content") for meta in root.iter("{*}meta")}
        self.assertEqual(metas, {"Content-Language": "ru", "language": "ru"})
        self.assertEqual(next(root.iter("{*}font")).get("face"), "serif")
        self.assertIn("font: bold 2em serif", next(root.iter("{*}style")).text)
        self.assertEqual(css, "html:lang(ru) p { text-indent: 2em; font: 1em serif }")

    def test_an_fb2_translation_names_the_language_of_the_original(self):
        source = self.directory / "b.fb2"
        source.write_text(
            f'<FictionBook xmlns="{FB2}"><description><title-info><book-title>雨中的信</book-title><lang>zh</lang>'
            '<translator><nickname>x</nickname></translator></title-info></description>'
            '<body><section><p>雨停了。</p></section></body></FictionBook>', encoding="utf-8")
        book = read_book(source)
        translate_all(book)
        output = self.directory / "b.ru.fb2"
        book.write(output)
        info = etree.parse(str(output)).getroot().find(f"{{{FB2}}}description/{{{FB2}}}title-info")
        names = [etree.QName(child).localname for child in info]
        self.assertEqual(names[names.index("lang"):names.index("lang") + 3], ["lang", "src-lang", "translator"])
        self.assertEqual(info.findtext(f"{{{FB2}}}src-lang"), "zh")
        self.assertEqual(info.findtext(f"{{{FB2}}}lang"), "ru")
        original = etree.parse(str(output)).getroot().find(f"{{{FB2}}}description/{{{FB2}}}src-title-info")
        self.assertIsNone(original.find(f"{{{FB2}}}src-lang"))
