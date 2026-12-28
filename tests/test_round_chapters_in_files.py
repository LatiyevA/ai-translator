"""Round 417: a translation of a TXT as an archive with a TXT for every chapter."""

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
from ai_translator.paths import default_output
from ai_translator.provider import Usage

TEXTS = {"《雪夜》": "«Снежная ночь»", "作者：林某": "Автор: Линь", "第一卷 山": "Том 1. Горы", "第一章 雪": "Глава 1. Снег / лёд: что?", "他来了。": "Он пришёл.",
         "衙门很大。": "Ямэнь был огромен.", "第二章 夜": "Глава 2. Ночь.", "她走了。": "Она ушла."}


class Backend:
    usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        return {"translations": [{"id": block["id"], "text": TEXTS[block["text"]]} for block in json.loads(data)["blocks"]]}


class ChaptersInFilesTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.book = self.folder / "book.txt"
        self.book.write_text("《雪夜》\n作者：林某\n\n第一卷 山\n\n第一章 雪\n\n他来了。\n衙门很大。\n\n第二章 夜\n\n她走了。\n", encoding="utf-8")

    def run_cli(self, *arguments, code=0):
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", str(self.book), "--no-auto-glossary", *map(str, arguments)]) or 0, code, output.getvalue())
        return output.getvalue()

    def read(self, path):
        with zipfile.ZipFile(path) as archive:
            self.assertIsNone(archive.testzip())
            return {name: archive.read(name).decode("utf-8") for name in archive.namelist()}

    def test_every_chapter_has_its_file(self):
        self.run_cli("-o", self.folder / "a.zip", "--footnotes")
        self.assertEqual(self.read(self.folder / "a.zip"), {
            "001 Глава 1. Снег лёд что.txt": "Том 1. Горы\n\nГлава 1. Снег / лёд: что?\n\nОн пришёл.\nЯмэнь был огромен.\n"
                                             "* Ямэнь — управа, присутственное место чиновника.\n",
            "002 Глава 2. Ночь.txt": "Глава 2. Ночь.\n\nОна ушла.\n"})
        first = (self.folder / "a.zip").read_bytes()
        self.run_cli("-o", self.folder / "a.zip", "--footnotes", "--force")
        self.assertEqual((self.folder / "a.zip").read_bytes(), first)

    def test_a_book_with_the_original_and_with_a_list_of_names(self):
        self.run_cli("-o", self.folder / "b.zip", "--bilingual")
        self.assertIn("Он пришёл.\n他来了。\n", self.read(self.folder / "b.zip")["001 Глава 1. Снег лёд что.txt"])

    def test_the_name_and_what_does_not_fit(self):
        self.assertEqual(default_output(self.book, "translate", book_format=".zip").name, "book.ru.zip")
        self.assertIn("нужен книге EPUB, FB2, DOCX или HTML", self.run_cli("--title", "Имя", "-o", self.folder / "c.zip", code=2))
        other = self.folder / "book.epub"
        self.run_cli("-o", other)
        self.book = other
        self.assertIn("тот же формат", self.run_cli("-o", self.folder / "d.zip", code=2))
