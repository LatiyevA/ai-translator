"""Round 186: the estimate notices chapters that the file has lost or mixed up."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main as cli


class ChapterGapTests(TestCase):
    def inspect(self, *headings):
        with TemporaryDirectory() as directory:
            book = Path(directory).resolve() / "book.txt"
            book.write_text("\n".join(f"{heading}\n{'走' * (index + 2)}了。" for index, heading in enumerate(headings)), encoding="utf-8")
            output, errors = io.StringIO(), io.StringIO()
            with redirect_stdout(output), redirect_stderr(errors):
                self.assertEqual(cli(["inspect", "--json-events", str(book)]), 0, errors.getvalue())
        return next((event for event in map(json.loads, output.getvalue().splitlines()) if event["event"] == "chapter_gaps"), None)

    def test_lost_chapters_are_named(self):
        event = self.inspect("第一章 雪", "第二章 雨", "第五章 风", "第六章 山")
        self.assertEqual((event["places"], event["missing"]), (1, True))
        self.assertIn("не хватает глав: после 第2章 сразу 第5章. Проверьте", event["message"])

    def test_mixed_up_chapters_are_named_apart(self):
        event = self.inspect("第1章", "第3章", "第2章", "第4章")
        self.assertEqual((event["places"], event["missing"]), (2, False))
        self.assertIn("не по порядку", event["message"])

    def test_ordinary_books_give_no_warning(self):
        for headings in (["第一卷 风", "第一章", "第二章", "第二卷 山", "第一章", "第二章"], ["第3章", "第4章"], ["雪", "雨"],
                         [f"第{number}章" for number in range(1, 60, 3)], ["第一章（上）", "第一章（下）", "第二章"]):
            with self.subTest(headings=headings[:3]):
                self.assertIsNone(self.inspect(*headings))
