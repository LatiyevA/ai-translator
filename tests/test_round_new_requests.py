"""Round 162: the plan says how many new requests a changed glossary or setting costs."""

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

DAYS = "一二三四五六七八九"


class Backend:
    usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        if "entries" in schema["properties"]:
            return {"entries": []}
        payload = json.loads(data)
        kind = "Правка" if "draft" in payload else "Перевод"
        return {"translations": [{"id": block["id"], "text": f"{kind}: " + " ".join(["слово"] * 100) + f" {len(payload['glossary'])}"}
                                 for block in payload["blocks"]]}


class NewRequestTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.book = self.folder / "book.txt"
        # Every paragraph is a batch of its own, and only the sixth one has the term.
        self.book.write_text("\n".join(f"第{day}天，" + "他走了很远的路，她在家里等他回来。" * 20 + ("青云门。" if day == "六" else "")
                                       for day in DAYS), encoding="utf-8")
        self.config = self.folder / "config.toml"
        self.config.write_text("batch_chars = 400\n", encoding="utf-8")
        self.terms = self.folder / "terms.json"
        self.terms.write_text("{}", encoding="utf-8")

    def events(self, command, *arguments):
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), \
                redirect_stdout(output), redirect_stderr(io.StringIO()):
            code = cli([command, "--json-events", "--config", str(self.config), "--glossary", str(self.terms), *arguments,
                        str(self.book)]) or 0
        self.assertEqual(code, 0, output.getvalue())
        return {event["event"]: event for event in map(json.loads, output.getvalue().splitlines())}

    def test_only_the_batches_with_the_term_are_counted(self):
        for options in (["--no-auto-glossary"], ["--no-auto-glossary", "--edit"], [], ["--parallel", "2"]):
            with self.subTest(options=options):
                self.terms.write_text("{}", encoding="utf-8")
                self.events("translate", "--force", *options)
                self.assertNotIn("new_requests", self.events("inspect", *options))
                self.terms.write_text('{"青云门": "Школа"}', encoding="utf-8")
                plan = self.events("inspect", *options)
                calls = self.events("translate", "--force", *options)["requests"]["calls"]
                self.assertEqual(plan["new_requests"]["requests"], calls)
                self.assertLessEqual(calls, 2)
                self.assertFalse(plan["cache_replay"]["complete"])
                pipeline.default_state_path(self.book).unlink()

    def test_editing_a_finished_book_counts_every_batch(self):
        self.events("translate", "--no-auto-glossary")
        plan = self.events("inspect", "--no-auto-glossary", "--edit")["new_requests"]
        self.assertEqual(plan["stages"], {"glossary": 0, "translate": 0, "edit": 9, "review": 0})
        self.assertIn("примерно 9 (редактура: 9)", plan["message"])

    def test_a_new_book_has_only_its_plan(self):
        self.assertNotIn("new_requests", self.events("inspect", "--no-auto-glossary"))
