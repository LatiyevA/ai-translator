"""Round 250: a line of an EPUB or an FB2 does not begin with a dash in the middle of a sentence."""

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
from ai_translator.ebook import typeset
from ai_translator.formats import read_book
from ai_translator.provider import Usage

TEXTS = {"第一章 雪": "Глава 1. Снег — это вода", "“走吧，”他说，“天亮了。”": "— Идём, — сказал он. — Уже светает.", "雪是水。": "Снег — это вода."}
SPEECH, THOUGHT = "—\u00a0Идём,\u00a0— сказал он.\u00a0— Уже светает.", "Снег\u00a0— это вода."


class Backend:
    usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        return {"translations": [{"id": block["id"], "text": TEXTS[block["text"]]} for block in json.loads(data)["blocks"]]}


class TypesetTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.book = self.folder / "book.txt"
        self.book.write_text("\n".join(TEXTS), encoding="utf-8")

    def run_cli(self, *arguments):
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", "--no-auto-glossary", "--force", *map(str, arguments)]) or 0, 0, output.getvalue())

    def text(self, path):
        if path.suffix == ".fb2":
            return path.read_text(encoding="utf-8")
        with zipfile.ZipFile(path) as archive:
            return "".join(archive.read(name).decode() for name in archive.namelist())

    def test_dashes(self):
        for text, wanted in (("— Да.", "—\u00a0Да."), ("⟦A1⟧— Да⟦A2⟧ — сказал", "⟦A1⟧—\u00a0Да⟦A2⟧\u00a0— сказал"), ("Он\n— Да", "Он\n—\u00a0Да"),
                             ("5–7 и ху-ли", "5–7 и ху-ли"), ("", ""),
                             ("Ему 10 лет, № 5 и т. д.", "Ему 10\u00a0лет, №\u00a05 и т.\u00a0д."), ("А. С. Пушкин в г. Пекине", "А.\u00a0С.\u00a0Пушкин в г.\u00a0Пекине"),
                             ("В 1937 году. Он ушёл. Она нет", "В 1937\u00a0году. Он ушёл. Она нет")):
            with self.subTest(text):
                self.assertEqual(typeset(text), wanted)
                self.assertEqual(typeset(wanted), wanted)

    def test_books_have_them_and_a_text_does_not(self):
        self.run_cli(self.book)
        self.assertNotIn("\u00a0", (self.folder / "book.ru.txt").read_text(encoding="utf-8"))
        for suffix in (".epub", ".fb2", ".fb2.zip"):
            with self.subTest(suffix):
                self.run_cli(self.book, "-o", self.folder / f"made{suffix}")
                source = self.folder / f"source{suffix}"
                read_book(self.book).writer(source, self.book)(source)
                self.run_cli(source, "-o", self.folder / f"result{suffix}")
                for name in ("made", "result"):
                    written = self.text(self.folder / f"{name}{suffix}")
                    self.assertIn(SPEECH, written)
                    self.assertIn(THOUGHT, written)
                    # The contents and the title of a chapter keep the usual spaces.
                    self.assertIn("Глава 1. Снег — это вода", written)
                    self.assertNotIn("Глава 1. Снег\u00a0", written)

    def test_a_paragraph_is_found_by_the_words_of_the_book(self):
        output = self.folder / "book.epub"
        self.run_cli(self.book, "-o", output)
        self.run_cli(self.book, "-o", output, "--fix", THOUGHT, "--fix-text", "Снег — вода.")
        self.assertIn("Снег\u00a0— вода.", self.text(output))
