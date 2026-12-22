"""Fixes the user approved on December 22 although they change requests for some cached books."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import test_fixes_formats as books
from ai_translator.formats import read_book


class Folder(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def rewrite(self, path: Path, name: str, change) -> None:
        with zipfile.ZipFile(path) as archive:
            entries = [(info, archive.read(info)) for info in archive.infolist()]
        with zipfile.ZipFile(path, "w") as archive:
            for info, data in entries:
                archive.writestr(info, change(data) if info.filename == name else data)


class MediaTypeTests(Folder):
    def test_a_chapter_whose_media_type_is_spelled_differently_is_translated(self):
        for spelling in ("Application/XHTML+XML", "application/xhtml+xml; charset=utf-8", " application/xhtml+xml"):
            with self.subTest(spelling=spelling):
                path = self.directory / "book.epub"
                books.write_epub(path, [("c0.xhtml", books.xhtml("<p>第一章正文。</p>"))])
                self.rewrite(path, "OEBPS/content.opf", lambda data: data.replace(
                    b'href="c0.xhtml" media-type="application/xhtml+xml"',
                    f'href="c0.xhtml" media-type="{spelling}"'.encode()))
                self.assertIn(["章", "第一章正文。"], books.sources(read_book(path)))


class InlineTargetTests(Folder):
    def test_units_are_the_same_with_and_without_chapters(self):
        bodies = {
            "anchor": '<div><p>第一章开始了。</p> <a id="c2"></a>第二章的文字。<br/>继续。</div>',
            "drawing": ('<div><p>第一章开始了。</p> <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
                        '<text id="c2">第二章标题</text></svg>第二章的文字。</div>'),
        }
        for kind, body in bodies.items():
            with self.subTest(kind=kind):
                path = self.directory / f"{kind}.epub"
                books.write_epub(path, [("c0.xhtml", books.xhtml(body))])
                self.rewrite(path, "OEBPS/nav.xhtml", lambda data: data.replace(
                    b'<li><a href="c0.xhtml">', b'<li><a href="c0.xhtml#c1">', 1).replace(
                    b"</ol></nav>", '<li><a href="c0.xhtml#c2">第二章</a></li></ol></nav>'.encode(), 1))
                plain = books.sources(read_book(path))
                chapters = read_book(path, with_chapters=True)
                self.assertEqual(books.sources(chapters), plain)
                self.assertGreaterEqual(len(chapters.chapters), 2)


class LongParagraphTests(TestCase):
    def test_a_paragraph_without_sentence_ends_is_cut_at_a_comma_and_keeps_numbers_whole(self):
        from ai_translator.pipeline import _split

        clause = "那一年里走过了很多地方，"
        text = clause * 199 + "他共计12345人在那一年里走过了很多地方，" * 30
        parts = list(_split(text, 2400))
        self.assertEqual("".join(parts), text)
        self.assertTrue(all(part.endswith("，") for part in parts[:-1]))
        self.assertTrue(all("12345" in part or "123" not in part for part in parts))

    def test_a_number_at_a_bare_cut_stays_whole(self):
        from ai_translator.pipeline import _split

        text = "门" * 2397 + "12345" + "门" * 100
        parts = list(_split(text, 2400))
        self.assertEqual("".join(parts), text)
        self.assertTrue(any(part.startswith("12345") for part in parts) or any(part.endswith("12345") for part in parts))
