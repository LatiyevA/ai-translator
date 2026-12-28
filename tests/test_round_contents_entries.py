"""The contents of an EPUB take the names of its chapters without asking the model for them again."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.formats import read_book
from ai_translator.provider import Usage

NAMES = "雪雨风云山河月"


class Backend:
    usage = Usage()

    def __init__(self):
        self.asked: list[str] = []

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        blocks = json.loads(data)["blocks"]
        self.asked.extend(block["text"] for block in blocks)
        return {"translations": [{"id": block["id"], "text": f"Глава {NAMES.index(block['text'][-1]) + 1}. Имя" if block["text"].startswith("第")
                                  else "Он ушёл."} for block in blocks]}


class ContentsTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        text = self.folder / "book.txt"
        text.write_text("".join(f"第{number}章 {name}\n\n他走了。\n\n" for number, name in enumerate(NAMES, 1)), encoding="utf-8")
        self.book, self.backend = self.folder / "book.epub", Backend()
        read_book(text).writer(self.book, text)(self.book)

    def run_cli(self, *arguments):
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: self.backend), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", "--no-auto-glossary", "--force", *arguments, str(self.book)]) or 0, 0, output.getvalue())

    def contents(self):
        with zipfile.ZipFile(self.folder / "book.ru.epub") as archive:
            return [archive.read(name).decode() for name in archive.namelist() if name.endswith(("nav.xhtml", ".ncx"))]

    def test_a_chapter_is_named_once(self):
        self.run_cli()
        for number, name in enumerate(NAMES, 1):
            heading = f"第{number}章 {name}"
            # Its page and the title of its page; the two contents take what the page says.
            self.assertEqual(self.backend.asked.count(heading), 2, heading)
            for table in self.contents():
                self.assertIn(f"Глава {number}. Имя", table)
        self.backend.asked.clear()
        self.run_cli("--fix", "Глава 3", "--fix-text", "Глава 3. Ветер")
        self.assertEqual(self.backend.asked, [])
        for table in self.contents():
            self.assertIn("Глава 3. Ветер", table)
            self.assertNotIn("Глава 3. Имя", table)
