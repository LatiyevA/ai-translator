"""A mistyped command, a book without a command and a wrong name of a file get the advice that helps."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main


class MistypedTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        (self.folder / "снег.txt").write_text("".join(f"第{number}章 雪\n他来到湖边。\n" for number in range(1, 6)), encoding="utf-8")

    def said(self, *args):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            try:
                self.code = main([str(arg) for arg in args])
            except SystemExit as exc:
                self.code = exc.code
        return output.getvalue()

    def test_a_command(self):
        self.assertIn("Может быть, translate?", self.said("tranlate", "a.txt"))
        self.assertEqual(self.code, 2)
        self.assertNotIn("Может быть", self.said("вперёд"))
        self.assertIn('ai-translator translate "снег.txt"', self.said("снег.txt"))

    def test_a_book(self):
        self.assertIn("Рядом есть «снег.txt»", self.said("inspect", self.folder / "снег.epub"))
        self.assertIn("Рядом есть «снег.txt»", self.said("inspect", self.folder / "снек.txt"))
        self.assertNotIn("Рядом", self.said("inspect", self.folder / "дождь.txt"))

    def test_chapters(self):
        book = self.folder / "снег.txt"
        for given, said in (("2-4", "с 2 по 4 из 5"), ("3-", "с 3 по 5 из 5"), ("=-2", "первые главы, 2 из 5"), ("4", "с 4 по 4 из 5")):
            with self.subTest(given):
                self.assertIn(said, self.said("inspect", book, *([f"--chapters{given}"] if given[0] == "=" else ["--chapters", given])))
        for given in ("4-2", "0", "две", "-", "1,2"):
            with self.subTest(given):
                self.assertIn("не промежуток глав", self.said("inspect", book, f"--chapters={given}"))
