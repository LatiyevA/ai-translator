"""EPUBs from real converters: contents entries whose id is gone, undeclared epub: prefixes, odd documents."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import test_fixes_formats as books
from ai_translator.formats import read_book


def replace_entry(path: Path, name: str, data: str) -> None:
    with zipfile.ZipFile(path) as archive:
        entries = [(info, archive.read(info)) for info in archive.infolist()]
    with zipfile.ZipFile(path, "w") as archive:
        for info, content in entries:
            archive.writestr(info, data.encode() if info.filename == name else content)


def nav(items: str, declared: bool = True) -> str:
    prefix = ' xmlns:epub="http://www.idpf.org/2007/ops"' if declared else ""
    return (f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"{prefix}>'
            f'<head><title>目录</title></head><body><nav epub:type="toc"><ol>{items}</ol></nav></body></html>')


class EpubReadingTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.directory / "book.epub"
        chapters = [(f"c{index}.xhtml", books.xhtml(f'<p class="title">{title}</p><p>正文{index}。</p>'))
                    for index, title in enumerate(("山雨", "风满楼", "归来"), 1)]
        books.write_epub(self.path, chapters, nav_in_spine=False)

    def titles(self) -> list[str]:
        return [chapter.title for chapter in read_book(self.path, with_chapters=True).chapters]

    def test_an_entry_whose_id_is_gone_starts_at_the_top_of_its_file(self):
        items = "".join(f'<li><a href="c{index}.xhtml#toc_{index}">{title}</a></li>'
                        for index, title in enumerate(("山雨", "风满楼", "归来"), 1))
        replace_entry(self.path, "OEBPS/nav.xhtml", nav(items))
        self.assertEqual(self.titles(), ["山雨", "风满楼", "归来"])

    def test_an_undeclared_epub_prefix_is_read_as_the_standard_one(self):
        items = "".join(f'<li><a href="c{index}.xhtml">{title}</a></li>'
                        for index, title in enumerate(("山雨", "风满楼", "归来"), 1))
        replace_entry(self.path, "OEBPS/nav.xhtml", nav(items, declared=False))
        replace_entry(self.path, "OEBPS/c2.xhtml", books.xhtml(
            '<p class="title">风满楼</p><p>正文2。</p><mbp:pagebreak/><p>正文&nbsp;续。</p>'))
        self.assertEqual(self.titles(), ["山雨", "风满楼", "归来"])
        book = read_book(self.path)
        books.translate_all(book)
        book.write(self.directory / "out.epub")
        with zipfile.ZipFile(self.directory / "out.epub") as archive:
            self.assertIn(b'xmlns:epub="http://www.idpf.org/2007/ops"', archive.read("OEBPS/nav.xhtml"))

    def test_chapters_without_a_body_element_are_translated(self):
        replace_entry(self.path, "OEBPS/c2.xhtml", '<?xml version="1.0" encoding="utf-8"?>'
                      '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>章</title></head>'
                      '<div><p>没有正文元素。</p></div></html>')
        replace_entry(self.path, "OEBPS/c3.xhtml", '<?xml version="1.0" encoding="utf-8"?>'
                      '<body xmlns="http://www.w3.org/1999/xhtml"><h2>归来</h2><p>根是正文。</p></body>')
        units = [unit.source for section in read_book(self.path).sections for unit in section]
        self.assertIn("没有正文元素。", units)
        self.assertIn("根是正文。", units)
        book = read_book(self.path)
        books.translate_all(book)
        book.write(self.directory / "out.epub")
        with zipfile.ZipFile(self.directory / "out.epub") as archive:
            for name in ("OEBPS/c2.xhtml", "OEBPS/c3.xhtml"):
                written = archive.read(name).decode()
                self.assertIn("<body>", written)
                self.assertIn("<html", written)
                self.assertFalse(books.has_han(written.split("<body>", 1)[1]), written)


def epub2(path: Path, pages: dict[str, str], ncx: dict[str, str] | None = None) -> None:
    """An EPUB 2 with the given pages in spine order and, when ncx is given, a table of label → href."""
    items = "".join(f'<item id="p{index}" href="{name}" media-type="application/xhtml+xml"/>'
                    for index, name in enumerate(pages))
    refs = "".join(f'<itemref idref="p{index}"/>' for index in range(len(pages)))
    toc = ' toc="ncx"' if ncx is not None else ""
    if ncx is not None:
        items += '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
    package = ('<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" '
               'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>书名</dc:title>'
               f'<dc:identifier id="id">x</dc:identifier></metadata><manifest>{items}</manifest>'
               f'<spine{toc}>{refs}</spine></package>')
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", books.CONTAINER)
        archive.writestr("OEBPS/content.opf", package)
        for name, body in pages.items():
            archive.writestr(f"OEBPS/{name}", books.xhtml(body).replace("<title>章</title>", "<title>书名</title>"))
        if ncx is not None:
            points = "".join(f'<navPoint id="n{index}"><navLabel><text>{label}</text></navLabel>'
                             f'<content src="{href}"/></navPoint>' for index, (label, href) in enumerate(ncx.items()))
            archive.writestr("OEBPS/toc.ncx", '<?xml version="1.0" encoding="utf-8"?><ncx xmlns='
                             f'"http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><navMap>{points}</navMap></ncx>')


class ChapterCatalogTests(TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "book.epub"

    def titles(self) -> list[str]:
        return [chapter.title for chapter in read_book(self.path, with_chapters=True).chapters]

    def test_calibre_split_parts_continue_their_chapter(self):
        epub2(self.path, {"index_split_000.html": "<h2>第一章 开始</h2><p>一。</p>",
                          "index_split_001.html": "<p>一续。</p>",
                          "index_split_002.html": "<h2>第二章 结束</h2><p>二。</p>",
                          "index_split_003.html": "<p>二续。</p>"})
        chapters = read_book(self.path, with_chapters=True).chapters
        self.assertEqual([chapter.title for chapter in chapters], ["第一章 开始", "第二章 结束"])
        self.assertEqual([len(chapter.spans) for chapter in chapters], [2, 2])

    def test_a_shorter_contents_label_names_the_heading_once(self):
        pages = {f"c{index}.html": f"<p>本章字数：3000</p><h2>{title}</h2><p>正文。</p>"
                 for index, title in enumerate(("第一章 开始", "第二章 风满楼"), 1)}
        for labels in (("第一章", "第二章"), ("开始", "风满楼")):
            with self.subTest(labels=labels):
                epub2(self.path, pages, dict(zip(labels, pages)))
                self.assertEqual(self.titles(), list(labels))

    def test_numbered_chapters_under_the_book_title_of_a_single_file(self):
        epub2(self.path, {"book.html": "<h1>书名</h1><p>作者：某某</p><h2>第一章 开始</h2><p>一。</p>"
                                       "<h2>第二章 风满楼</h2><p>二。</p><h3>第一节</h3><p>节。</p>"})
        self.assertEqual(self.titles(), ["书名", "第一章 开始", "第二章 风满楼"])
