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
