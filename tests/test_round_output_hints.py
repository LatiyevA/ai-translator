"""Round 57: hints for an existing output, a folder given as output and a book with one chapter."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator.cli import main as cli
from test_translator import FakeCodex


class OutputHintTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch("ai_translator.pipeline.Codex", FakeCodex))
        FakeCodex.calls = []
        FakeCodex.stop_after = None
        self.book = self.directory / "Book.txt"
        self.book.write_text("第1章 开始\n哈利推开门。\n赫敏笑了。\n", encoding="utf-8")

    def invoke(self, *args, expected=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            status = cli(["--json-events" if arg == "JSON" else str(arg) for arg in args])
        self.assertEqual(status, expected, stderr.getvalue() or stdout.getvalue())
        return [json.loads(line) for line in stdout.getvalue().splitlines()]

    def test_an_existing_output_without_replace_existing_names_force_alone(self):
        self.invoke("translate", "JSON", "--no-auto-glossary", self.book)
        events = self.invoke("translate", "JSON", "--no-auto-glossary", self.book, expected=1)
        message = next(event for event in events if event["event"] == "error")["message"]
        self.assertIn("Для замены укажите --force.", message)
        self.assertNotIn("--replace-existing", message)

    def test_a_folder_as_output_is_named_as_a_folder(self):
        folder = self.directory / "out"
        folder.mkdir()
        for args, option, name in ((("translate", "-o", folder), "--output", "Book.ru.txt"),
                                   (("glossary", "-o", folder), "--output", "Book.glossary.json"),
                                   (("translate", "--save-glossary", folder), "--save-glossary",
                                    "Book.glossary.json")):
            with self.subTest(args=args):
                events = self.invoke(args[0], "JSON", *args[1:], self.book, expected=2)
                message = events[0]["message"]
                self.assertEqual(events[0]["event"], "usage_error")
                self.assertIn(f"{option} ждёт путь к файлу, а {folder} — папка", message)
                self.assertIn(str(folder / name), message)
        self.assertFalse(FakeCodex.calls)

    def test_a_book_with_one_chapter_says_so(self):
        events = self.invoke("translate", "JSON", "--no-auto-glossary", "--parallel", "3", self.book)
        message = next(event for event in events if event["event"] == "parallel")["message"]
        self.assertEqual(message, "В книге одна глава. Перевод идёт последовательно.")
