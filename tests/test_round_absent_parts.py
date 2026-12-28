"""An EPUB without some of the parts it names, or without an order of reading, is translated as far as it goes, and the reader is told."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main as cli
from ai_translator.formats import read_book
from test_fixes_formats import sources, translate_all, write_epub, xhtml


class AbsentPartsTests(TestCase):
    def setUp(self) -> None:
        self.path = Path(self.enterContext(TemporaryDirectory())).resolve() / "book.epub"

    def write(self, names: list[str]) -> None:
        write_epub(self.path, [(f"c{number}.xhtml", xhtml(f"<h1>第{number}章 雪</h1><p>他走了{number}步。</p>")) for number in range(1, 4)], names=names, nav_in_spine=False)

    def rewrite(self, change) -> None:
        with zipfile.ZipFile(self.path) as archive:
            entries = {name: archive.read(name) for name in archive.namelist()}
        entries["OEBPS/content.opf"] = change(entries["OEBPS/content.opf"].decode()).encode()
        with zipfile.ZipFile(self.path, "w") as archive:
            for name, data in entries.items():
                archive.writestr(name, data)

    def test_the_parts_that_are_there_are_translated(self) -> None:
        self.write(["c1.xhtml", "gone.xhtml", "c2.xhtml", "c3.xhtml"])
        book = read_book(self.path)
        self.assertEqual(("OEBPS/gone.xhtml",), book.absent)
        self.assertIn("他走了3步。", [text for section in sources(book) for text in section])
        translate_all(book)
        book.write(output := self.path.with_name("out.epub"))
        with zipfile.ZipFile(output) as archive:
            self.assertNotIn(b"gone.xhtml", archive.read("OEBPS/content.opf"))
        self.assertEqual((), read_book(output).absent)

    def test_the_reader_is_told(self) -> None:
        self.write(["c1.xhtml", "gone.xhtml", "c2.xhtml", "c3.xhtml"])
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertFalse(cli(["inspect", str(self.path), "--json-events", "--no-auto-glossary"]))
        told = [event for line in output.getvalue().splitlines() if line.startswith("{") and (event := json.loads(line)).get("kind", event.get("event")) == "absent"]
        self.assertEqual([["OEBPS/gone.xhtml"]], [event["files"] for event in told])

    def test_a_book_with_most_of_it_gone_is_refused(self) -> None:
        self.write(["gone.xhtml", "c1.xhtml", "lost.xhtml"])
        with self.assertRaisesRegex(ValueError, "нет файла OEBPS/gone.xhtml"):
            read_book(self.path)

    def test_a_book_without_an_order_of_reading(self) -> None:
        self.write(["c1.xhtml", "c2.xhtml", "c3.xhtml"])
        self.rewrite(lambda package: package[:package.index("<itemref")] + package[package.index("</spine>"):])
        book = read_book(self.path, with_chapters=True)
        story = [text for section in sources(book) for text in section if "步" in text]
        self.assertEqual(["他走了1步。", "他走了2步。", "他走了3步。"], story)
        translate_all(book)
        book.write(output := self.path.with_name("out.epub"))
        with zipfile.ZipFile(output) as archive:
            self.assertEqual(3, archive.read("OEBPS/content.opf").count(b"<itemref"))
