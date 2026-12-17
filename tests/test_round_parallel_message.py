"""Round 48: the parallel message counts the lane of text outside the chapters, which runs beside them."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator.cli import main as cli

from test_fixes_formats import write_epub, xhtml
from test_translator import FakeCodex


class ParallelMessageTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        FakeCodex.calls = []
        FakeCodex.stop_after = None
        fake = patch("ai_translator.pipeline.Codex", FakeCodex)
        fake.start()
        self.addCleanup(fake.stop)

    def parallel_event(self, source):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            status = cli(["translate", "--json-events", "--no-auto-glossary", "--parallel", "2", str(source)])
        self.assertEqual(status, 0, stderr.getvalue())
        events = [json.loads(line) for line in (stdout.getvalue() + stderr.getvalue()).splitlines()
                  if line.startswith("{")]
        return next(event for event in events if event["event"] == "parallel")

    def test_the_book_title_lane_beside_one_chapter_is_not_called_sequential(self):
        source = self.directory / "book.epub"
        write_epub(source, [("c0.xhtml", xhtml("<h1>第一章</h1><p>雨停了。</p>"))], nav_in_spine=False)
        event = self.parallel_event(source)
        self.assertEqual((event["lanes"], event["workers"]), (1, 2))
        self.assertNotIn("последовательно", event["message"])
        self.assertIn("потоков: 2", event["message"])

    def test_a_txt_book_with_one_chapter_stays_sequential(self):
        source = self.directory / "book.txt"
        source.write_text("第一章\n雨停了。\n", encoding="utf-8")
        event = self.parallel_event(source)
        self.assertEqual(event["workers"], 1)
        self.assertIn("последовательно", event["message"])
