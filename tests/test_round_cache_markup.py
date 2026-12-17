"""Markup changes the user approved: some EPUB and FB2 units change, so their cache answers are asked again."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import re
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.formats import read_book

CONTAINER = (b'<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
             b'<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
             b'</rootfiles></container>')


def write_epub(path: Path, body: str, nav: str) -> None:
    opf = ('<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
           'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">x'
           '</dc:identifier><dc:title>书</dc:title><dc:language>zh</dc:language></metadata><manifest>'
           '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
           '<item id="c1" href="c1.xhtml" media-type="application/xhtml+xml" properties="svg"/></manifest>'
           '<spine><itemref idref="c1"/></spine></package>')
    toc = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" '
           'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>目录</title></head><body><nav epub:type="toc"><ol>'
           f"{nav}</ol></nav></body></html>")
    page = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" '
            'xmlns:svg="http://www.w3.org/2000/svg"><head><title>章</title></head>'
            f"<body>{body}</body></html>")
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(zipfile.ZipInfo("mimetype"), b"application/epub+zip")
        archive.writestr("META-INF/container.xml", CONTAINER)
        for name, data in (("content.opf", opf), ("nav.xhtml", toc), ("c1.xhtml", page)):
            archive.writestr("OEBPS/" + name, data.encode())


class MarkupTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()

    def sources(self, body, nav):
        path = self.directory / "book.epub"
        write_epub(path, body, nav)
        book = read_book(path, with_chapters=True)
        return [unit.source for section in book.sections for unit in section], book.chapters

    def test_an_anchor_in_the_middle_of_a_line_does_not_cut_the_sentence(self):
        body = '<div><p>第一段。</p>他走了很远的路，<a id="c2"/>终于到了家。</div><p>她来了。</p>'
        texts, chapters = self.sources(body, '<li><a href="c1.xhtml">开始</a></li><li><a href="c1.xhtml#c2">回家</a></li>')
        self.assertIn("他走了很远的路，终于到了家。", [re.sub("⟦A[0-9]+⟧", "", text) for text in texts])
        self.assertNotIn("终于到了家。", texts)
        self.assertEqual(len(chapters), 2)

    def test_a_drawing_with_a_chapter_title_inside_a_line_keeps_the_line_whole(self):
        drawing = ('<svg:svg width="10" height="10"><svg:foreignObject width="10" height="10">'
                   '<h2 xmlns="http://www.w3.org/1999/xhtml" id="t">第二章</h2></svg:foreignObject></svg:svg>')
        body = f"<div>他说完了这句话{drawing}然后离开了。</div><p>她来了。</p>"
        texts, _ = self.sources(body, '<li><a href="c1.xhtml">开始</a></li><li><a href="c1.xhtml#t">第二章</a></li>')
        self.assertTrue(any("他说完了这句话" in text and "然后离开了。" in text for text in texts), texts)
        self.assertIn("第二章", texts)

    def test_fb2_image_captions_are_translated(self):
        path = self.directory / "book.fb2"
        path.write_text(
            '<?xml version="1.0" encoding="utf-8"?><FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0" '
            'xmlns:l="http://www.w3.org/1999/xlink"><description><title-info><book-title>书</book-title>'
            '<lang>zh</lang></title-info></description><body><section><p>他走了。</p>'
            '<image l:href="#c.jpg" alt="封面" title="封面图"/></section></body></FictionBook>', encoding="utf-8")
        book = read_book(path)
        units = [unit for section in book.sections for unit in section]
        self.assertIn("封面", [unit.source for unit in units])
        self.assertIn("封面图", [unit.source for unit in units])
        for unit in units:
            unit.replace({"封面": "Обложка", "封面图": "Рисунок обложки"}.get(unit.source, "Он ушёл."))
        output = self.directory / "out.fb2"
        book.write(output)
        written = output.read_text(encoding="utf-8")
        self.assertIn('alt="Обложка"', written)
        self.assertIn('title="Рисунок обложки"', written)
