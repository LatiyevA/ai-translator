"""Round 419: the report names the chapters with the most doubts."""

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

RIGHT, WRONG = ("路很宽。", "Дорога была широкой."), (("他生气了。", "Он обрадовался."), ("雨停了。", "Пошёл дождь."), ("天亮了。", "Стемнело."), ("他哭了。", "Он засмеялся."))


class Backend:
    usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        texts = dict((RIGHT, *WRONG))
        return {"translations": [{"id": block["id"], "text": texts.get(block["text"]) or f"Глава {block['text'][1]}. Дом"} for block in json.loads(data)["blocks"]]}


class WorstChaptersTests(TestCase):
    def report(self, chapters):
        with TemporaryDirectory() as folder:
            book, output = Path(folder, "book.txt"), io.StringIO()
            book.write_text("".join(f"第{number}章 家\n\n{''.join(line + chr(10) for line in lines)}\n" for number, lines in enumerate(chapters, 1)), encoding="utf-8")
            with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
                self.assertEqual(cli(["translate", str(book), "--no-auto-glossary", "--proofreading", "--json-events"]) or 0, 0, output.getvalue())
        return next((event for line in output.getvalue().splitlines() if (event := json.loads(line))["event"] == "worst_chapters"), None)

    def test_the_chapter_is_named_by_its_translation(self):
        event = self.report([[RIGHT[0]], [RIGHT[0], WRONG[0][0]], [source for source, _ in WRONG], [RIGHT[0]], [RIGHT[0]], [RIGHT[0]]])
        self.assertEqual(event["chapters"], [{"number": 3, "title": "Глава 3. Дом", "doubts": 4}])
        self.assertIn("«Глава 3. Дом» — 4. Начните с этих глав.", event["message"])

    def test_nothing_is_said_of_a_book_that_is_even(self):
        self.assertIsNone(self.report([[RIGHT[0]]] * 6))
        self.assertIsNone(self.report([[source for source, _ in WRONG]] * 6))
        self.assertIsNone(self.report([[RIGHT[0]], [source for source, _ in WRONG]]))
