"""Round 22: the cache plan of a parallel run counts every chapter, and a one-chapter selection is named."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.provider import Usage

TEXTS = {"第一章": "Глава первая", "第二章": "Глава вторая", "第三章": "Глава третья",
         "哈利推开门。": "Гарри толкнул дверь.", "赫敏笑了。": "Гермиона улыбнулась.", "罗恩走进来。": "Рон вошёл."}
BOOK = "第一章\n哈利推开门。\n\n第二章\n赫敏笑了。\n\n第三章\n罗恩走进来。\n"


class Backend:
    calls: list[str] = []

    def __init__(self, timeout):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        Backend.calls.append("edit" if "draft" in payload else "translate")
        return {"translations": [{"id": block["id"], "text": TEXTS[block["text"]]} for block in payload["blocks"]]}


class LaneTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.book = Path(folder.name) / "book.txt"
        self.book.write_text(BOOK, encoding="utf-8")
        Backend.calls = []

    def run_command(self, *arguments):
        stdout = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: Backend(timeout)), \
                redirect_stdout(stdout), redirect_stderr(io.StringIO()) as stderr:
            status = cli([arguments[0], "--json-events", "--no-auto-glossary", *arguments[1:], str(self.book)])
        self.assertEqual(status, 0, stderr.getvalue())
        return [json.loads(line) for line in (stdout.getvalue() + stderr.getvalue()).splitlines()
                if line.startswith("{")]

    def event(self, events, kind):
        return next(event for event in events if event["event"] == kind)

    def test_the_plan_counts_the_saved_answers_of_every_chapter(self):
        self.run_command("translate", "--parallel", "3")
        replay = self.event(self.run_command("inspect", "--parallel", "3", "--edit"), "cache_replay")
        self.assertEqual((replay["reusable_answers"], replay["first_missing_stage"]), (3, "edit"))
        self.assertIn("в каждой главе", replay["message"])
        Backend.calls = []
        requests = self.event(self.run_command("translate", "--parallel", "3", "--edit", "--force"), "requests")
        self.assertEqual((requests["calls"], requests["cache_hits"]), (3, 3))
        self.assertEqual(Backend.calls, ["edit"] * 3)

    def test_a_sequential_plan_still_stops_at_the_first_new_request(self):
        self.run_command("translate")
        replay = self.event(self.run_command("inspect", "--edit"), "cache_replay")
        self.assertEqual((replay["reusable_answers"], replay["first_missing_stage"]), (1, "edit"))
        self.assertNotIn("в каждой главе", replay["message"])

    def test_a_selection_inside_one_chapter_is_not_called_a_book_without_chapters(self):
        events = self.run_command("sample", "--parallel", "3", "--chapter", "2",
                                  "-o", str(self.book.with_name("sample.txt")))
        self.assertEqual(self.event(events, "parallel")["message"],
                         "Выбранные пакеты относятся к одной главе. Перевод идёт последовательно.")

    def test_a_book_without_chapters_says_so(self):
        self.book.write_text("哈利推开门。\n\n赫敏笑了。\n", encoding="utf-8")
        events = self.run_command("translate", "--parallel", "3")
        self.assertEqual(self.event(events, "parallel")["message"],
                         "Границы глав не найдены. Перевод идёт последовательно.")
