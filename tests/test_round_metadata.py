"""Round 27: a translated EPUB is not sorted under its Chinese title and author."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from test_fixes_formats import translate_all, write_epub, xhtml

from ai_translator.formats import read_book

METADATA = (
    '<dc:creator id="a" xmlns:opf="http://www.idpf.org/2007/opf" opf:file-as="王, 小明">王小明</dc:creator>'
    '<meta refines="#id" property="file-as">ID</meta>'
    '<meta refines="#a" property="file-as">王, 小明</meta>'
    '<meta refines="#a" property="alternate-script" xml:lang="zh">王小明</meta>'
    '<meta name="calibre:title_sort" content="测试书"/>'
    '<meta id="c" property="belongs-to-collection">冬天系列</meta>'
    '<meta refines="#c" property="file-as">冬天系列</meta>'
)


class SortKeyTests(TestCase):
    def test_chinese_sort_keys_of_translated_names_are_dropped(self):
        directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        source = directory / "book.epub"
        write_epub(source, [("c0.xhtml", xhtml("<p>他走了。</p>"))], metadata=METADATA)
        book = read_book(source)
        translate_all(book)
        output = directory / "out.epub"
        book.write(output)
        with zipfile.ZipFile(output) as archive:
            package = archive.read("OEBPS/content.opf").decode("utf-8")
        for kept in ('property="alternate-script" xml:lang="zh">王小明</meta>', '<meta refines="#id" property="file-as">ID</meta>'):
            self.assertIn(kept, package)
        for dropped in ("王, 小明", "calibre:title_sort", '<meta refines="#c" property="file-as">'):
            self.assertNotIn(dropped, package)
