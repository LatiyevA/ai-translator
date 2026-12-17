"""Round 30: sections of a listed chapter stay inside it, and a title on two lines gets a space between them."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main as cli

from test_fixes_formats import write_epub, xhtml

SECTIONS = "".join(f"<h3>第{number}节 小标题</h3><p>哈利推开门。</p>" for number in "一二三")
FB2 = """<?xml version="1.0" encoding="utf-8"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><description><title-info>
<book-title>书</book-title><lang>zh</lang></title-info></description><body>
<section><title><p>第一章</p><p>风起云涌</p></title><p>哈利推开门。</p></section>
<section><title><p>第二章</p><p>山雨欲来</p></title><p>赫敏笑了。</p></section>
</body></FictionBook>"""


def relabel(book: Path, labels: list[str]) -> None:
    """Give the table of contents these labels, one per chapter file, or no entries for an empty list."""
    with zipfile.ZipFile(book) as archive:
        entries = [(info, archive.read(info)) for info in archive.infolist()]
    with zipfile.ZipFile(book, "w") as archive:
        for info, data in entries:
            if info.filename == "OEBPS/nav.xhtml":
                text = data.decode()
                start, end = text.index("<ol>") + 4, text.index("</ol>")
                items = "".join(f'<li><a href="c{index}.xhtml">{label}</a></li>' for index, label in enumerate(labels))
                data = (text[:start] + items + text[end:]).encode()
            archive.writestr(info, data)


class Base(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()

    def chapters(self, book: Path) -> list[str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            status = cli(["inspect", "--list-chapters", "--json-events", str(book)])
        self.assertEqual(status, 0, stderr.getvalue())
        return [chapter["title"] for chapter in json.loads(stdout.getvalue().splitlines()[0])["chapters"]]


class SectionTests(Base):
    def test_sections_of_a_listed_chapter_do_not_become_chapters(self):
        book = self.folder / "book.epub"
        write_epub(book, [(f"c{index}.xhtml", xhtml(f"<h2>第{number}章 远方</h2><p>赫敏笑了。</p>{SECTIONS}"))
                          for index, number in enumerate("一二")])
        relabel(book, ["第一章 远方", "第二章 远方"])
        self.assertEqual(self.chapters(book), ["第一章 远方", "第二章 远方"])

    def test_a_section_listed_by_a_short_label_keeps_the_other_sections(self):
        book = self.folder / "book.epub"
        body = ("<h2>第一章 远方</h2><p>赫敏笑了。</p><h5>第一节 山雨</h5><p>哈利推开门。</p>"
                "<h5>第二节 风起</h5><p>哈利推开门。</p>")
        write_epub(book, [("c0.xhtml", xhtml(body)), ("c1.xhtml", xhtml("<h4>第三节 云涌</h4><p>赫敏笑了。</p>"))])
        relabel(book, ["第一章 远方", "云涌"])
        self.assertEqual(self.chapters(book), ["第一章 远方", "第一节 山雨", "第二节 风起", "云涌"])

    def test_chapters_missing_from_a_table_of_volumes_are_still_found(self):
        book = self.folder / "book.epub"
        volume = "".join(f"<h2>第{number}章 远方</h2><p>赫敏笑了。</p>{SECTIONS}" for number in "一二")
        write_epub(book, [("c0.xhtml", xhtml(f"<h1>第一卷 开端</h1>{volume}"))])
        relabel(book, ["第一卷 开端"])
        self.assertEqual(self.chapters(book), ["第一卷 开端", "第一章 远方", "第二章 远方"])


class TitleTests(Base):
    def test_a_line_break_in_an_epub_heading_becomes_a_space(self):
        book = self.folder / "book.epub"
        write_epub(book, [("c0.xhtml", xhtml("<h2>第一章<br/>风起云涌</h2><p>哈利推开门。</p>")),
                          ("c1.xhtml", xhtml("<h2><span>第二</span>章 山雨<br/>欲来</h2><p>赫敏笑了。</p>"))])
        relabel(book, [])
        self.assertEqual(self.chapters(book), ["第一章 风起云涌", "第二章 山雨 欲来"])

    def test_paragraphs_of_an_fb2_title_are_joined_with_a_space(self):
        book = self.folder / "book.fb2"
        book.write_text(FB2, encoding="utf-8")
        self.assertEqual(self.chapters(book), ["第一章 风起云涌", "第二章 山雨欲来"])
