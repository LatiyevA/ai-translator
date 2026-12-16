"""Round 20: the rewritten EPUB keeps file names, style sheets, scripts and empty tags as readers expect them."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import unicodedata
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main

from test_fixes_formats import sources, translate_all, write_epub, xhtml

from ai_translator.formats import read_book

PLAIN_PAGE = '<?xml version="1.0" encoding="utf-8"?><html><head><title>章</title></head><body><p>中文</p><div></div></body></html>'


class EpubOutputTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))

    def translated(self, source: Path) -> zipfile.ZipFile:
        book = read_book(source)
        translate_all(book)
        output = self.directory / "out.epub"
        book.write(output)
        return self.enterContext(zipfile.ZipFile(output))

    def test_a_decomposed_name_that_the_manifest_also_uses_is_kept(self):
        decomposed = unicodedata.normalize("NFD", "café.xhtml")
        source = self.directory / "nfd.epub"
        write_epub(source, [(decomposed, xhtml("<p>她来了。</p>"))])
        archive = self.translated(source)
        self.assertIn(f"OEBPS/{decomposed}", archive.namelist())
        self.assertIn("Перевод", archive.read(f"OEBPS/{decomposed}").decode())

    def test_a_decomposed_name_is_still_composed_when_the_manifest_composes_it(self):
        decomposed = unicodedata.normalize("NFD", "café.xhtml")
        source = self.directory / "mixed.epub"
        write_epub(source, [(decomposed, xhtml("<p>她来了。</p>"))], names=["café.xhtml"])
        archive = self.translated(source)
        self.assertIn("OEBPS/café.xhtml", archive.namelist())
        self.assertNotIn(f"OEBPS/{decomposed}", archive.namelist())

    def test_a_rewritten_style_sheet_keeps_the_comments_that_hide_its_cdata_markers(self):
        style = '<style type="text/css">/*<![CDATA[*/ p > b { writing-mode: vertical-rl; } /*]]>*/</style>'
        source = self.directory / "style.epub"
        write_epub(source, [("c0.xhtml", xhtml("<p>雨停了。</p>", head=style))])
        chapter = self.translated(source).read("OEBPS/c0.xhtml").decode()
        self.assertIn("<style type=\"text/css\">/*<![CDATA[*/ p > b { writing-mode: horizontal-tb; } /*]]>*/</style>",
                      chapter)

    def test_named_entities_inside_a_script_section_are_left_alone(self):
        script = '<script><![CDATA[ var s = "&copy;"; ]]></script><!-- &hellip; -->'
        source = self.directory / "entities.epub"
        write_epub(source, [("c0.xhtml", xhtml("<p>文字&nbsp;内容</p>", head=script, doctype="<!DOCTYPE html>"))])
        chapter = self.translated(source).read("OEBPS/c0.xhtml").decode()
        self.assertIn('<![CDATA[ var s = "&copy;"; ]]>', chapter)
        self.assertIn("<!-- &hellip; -->", chapter)
        self.assertIn("Перевод", chapter)

    def test_an_empty_element_without_the_xhtml_namespace_is_not_self_closed(self):
        source = self.directory / "plain.epub"
        write_epub(source, [("c0.xhtml", PLAIN_PAGE)])
        chapter = self.translated(source).read("OEBPS/c0.xhtml").decode()
        self.assertIn("<div></div>", chapter)
        self.assertNotIn("<div/>", chapter)


    def test_xhtml_inside_an_svg_foreign_object_is_translated(self):
        picture = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><title>封面</title>'
                   '<foreignObject width="10" height="10"><div xmlns="http://www.w3.org/1999/xhtml">'
                   '<h1>第一章</h1><p>图里的字。</p></div></foreignObject></svg>')
        source = self.directory / "foreign.epub"
        write_epub(source, [("c0.xhtml", xhtml(f"<p>正文。</p><div>{picture}</div>"))])
        self.assertIn(["章", "正文。", "封面", "第一章", "图里的字。"], sources(read_book(source)))
        chapter = self.translated(source).read("OEBPS/c0.xhtml").decode()
        self.assertNotIn("图里的字", chapter)
        self.assertIn("<h1>Перевод</h1>", chapter)

    def test_svg_labels_without_a_foreign_object_keep_their_units(self):
        picture = ('<svg xmlns="http://www.w3.org/2000/svg"><title>标题</title><g><text x="1" y="2">图中文</text>'
                   '<desc>说明</desc></g></svg>')
        source = self.directory / "labels.epub"
        write_epub(source, [("c0.xhtml", xhtml(f"<p>他说{picture}然后</p>"))])
        self.assertIn(["章", "他说⟦A1⟧然后", "标题", "图中文", "说明"], sources(read_book(source)))


if __name__ == "__main__":
    main()
