"""Round 33: a name with typographic punctuation keeps its glossary form, and notes describe the published text."""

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

NOTE = "Число, дата или время не проверены автоматически"


class Backend:
    answers: dict = {}
    repaired: str | None = None

    def __init__(self, timeout):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        if "choices" in schema["properties"] and Backend.repaired is not None:
            return {"choices": [{"id": key, "version": "repaired", "text": Backend.repaired}
                                for key in payload["changed"]]}
        if "choices" in schema["properties"]:
            return {"choices": [{"id": key, "version": "draft"} for key in payload["changed"]]}
        stage = "edit" if "draft" in payload else "translate"
        return {"translations": [{"id": block["id"], "text": Backend.answers[stage][block["text"]]}
                                 for block in payload["blocks"]]}


class Base(TestCase):
    def setUp(self):
        Backend.repaired = None
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()

    def run_command(self, book: Path, *arguments):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: Backend(timeout)), \
                redirect_stdout(stdout), redirect_stderr(stderr):
            status = cli(["translate", "--json-events", "--no-auto-glossary", *arguments,
                          "-o", str(self.folder / "out.txt"), str(book)])
        self.assertEqual(status, 0, stderr.getvalue())
        return [json.loads(line) for line in (stdout.getvalue() + stderr.getvalue()).splitlines()
                if line.startswith("{")]


class TypographyTests(Base):
    def test_a_curly_apostrophe_or_a_non_breaking_hyphen_keeps_the_glossary_name(self):
        book = self.folder / "book.txt"
        book.write_text("奥尼尔走进房间。\n\n让保罗笑了。\n", encoding="utf-8")
        glossary = self.folder / "glossary.json"
        glossary.write_text(json.dumps({"奥尼尔": {"ru": "О'Нил"}, "让保罗": {"ru": "Жан-Поль"}}, ensure_ascii=False),
                            encoding="utf-8")
        Backend.answers = {"translate": {"奥尼尔走进房间。": "О’Нил вошёл в комнату.",
                                         "让保罗笑了。": "Жан\u2011Поль улыбнулся."}}
        self.run_command(book, "--glossary", str(glossary))
        self.assertEqual((self.folder / "out.txt").read_text(encoding="utf-8"),
                         "О’Нил вошёл в комнату.\n\nЖан\u2011Поль улыбнулся.\n")


class NoteTests(Base):
    def items(self, events):
        return [event["message"] for event in events if event["event"] == "proofreading_item"]

    def test_a_number_note_of_an_edit_the_review_set_aside_is_not_reported(self):
        book = self.folder / "book.txt"
        book.write_text("七八个\n", encoding="utf-8")
        Backend.answers = {"translate": {"七八个": "семь-восемь"}, "edit": {"七八个": "7–8"}}
        events = self.run_command(book, "--edit", "--review-edits", "--proofreading")
        self.assertEqual((self.folder / "out.txt").read_text(encoding="utf-8"), "семь-восемь\n")
        self.assertFalse([item for item in self.items(events) if NOTE in item])

    def test_a_number_note_of_a_draft_the_edit_replaced_is_not_reported(self):
        book = self.folder / "book.txt"
        book.write_text("七八个\n", encoding="utf-8")
        Backend.answers = {"translate": {"七八个": "7–8"}, "edit": {"七八个": "семь-восемь"}}
        events = self.run_command(book, "--edit", "--proofreading")
        self.assertEqual((self.folder / "out.txt").read_text(encoding="utf-8"), "семь-восемь\n")
        self.assertFalse([item for item in self.items(events) if NOTE in item])

    def test_a_note_on_the_published_edit_is_still_reported(self):
        book = self.folder / "book.txt"
        book.write_text("七八个\n", encoding="utf-8")
        Backend.answers = {"translate": {"七八个": "семь-восемь"}, "edit": {"七八个": "7–8"}}
        events = self.run_command(book, "--edit", "--proofreading")
        self.assertTrue([item for item in self.items(events) if NOTE in item and " · редактура · " in item])

    def test_a_note_on_a_repaired_version_names_the_review(self):
        book = self.folder / "book.txt"
        book.write_text("七八个\n", encoding="utf-8")
        Backend.answers = {"translate": {"七八个": "семь-восемь"}, "edit": {"七八个": "семь или восемь"}}
        Backend.repaired = "7–8"
        events = self.run_command(book, "--edit", "--repair-review", "--proofreading")
        self.assertEqual((self.folder / "out.txt").read_text(encoding="utf-8"), "7–8\n")
        self.assertTrue([item for item in self.items(events) if NOTE in item and " · сверка · " in item])
