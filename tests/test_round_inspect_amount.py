"""inspect says how much Chinese text a run holds, which tells more about its cost than the number of requests."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main as cli


class AmountTests(TestCase):
    def inspect(self, *arguments):
        with TemporaryDirectory() as directory:
            book = Path(directory, "book.txt")
            # 604 characters in two chapters: 第一章 and 第二章 are the other six.
            book.write_text("第一章\n" + "他走进门，OK 12。\n" * 100 + "第二章\n" + "雨停了。\n" * 68, encoding="utf-8")
            output = io.StringIO()
            with redirect_stdout(output), redirect_stderr(io.StringIO()):
                self.assertEqual(cli(["inspect", "--json-events", *arguments, str(book)]), 0)
        return next(event for line in output.getvalue().splitlines()
                    if (event := json.loads(line))["event"] == "inspection")

    def test_the_whole_book_and_a_sample_are_counted(self):
        event = self.inspect()
        self.assertEqual(event["characters"], 610)
        self.assertIn(" Иероглифов: 610. ", event["message"])
        event = self.inspect("--for", "sample", "--chapter", "2")
        self.assertEqual(event["characters"], 207)
        self.assertIn(" Иероглифов в пробе: 207. ", event["message"])
