"""Round 170: a sample shows how many tokens the whole book will take."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import _rounded
from ai_translator.cli import main as cli
from ai_translator.provider import Usage


class ProjectionTests(TestCase):
    def test_two_digits_are_enough(self):
        for amount, text in ((7, "7"), (456, "460"), (999, "1 тыс."), (3210, "3,2 тыс."), (84321, "84 тыс."), (123456, "120 тыс."),
                             (999999, "1 млн"), (1949999, "1,9 млн"), (250000000, "250 млн")):
            with self.subTest(amount=amount):
                self.assertEqual(_rounded(amount), text)

    def test_only_a_sample_without_cached_answers_is_projected(self):
        class Backend:
            def __init__(self):
                self.usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                blocks = json.loads(data)["blocks"]
                self.usage.add({"input_tokens": 1000, "output_tokens": 300})
                return {"translations": [{"id": block["id"], "text": " ".join(["слово"] * 100)} for block in blocks]}

        with TemporaryDirectory() as folder:
            book, config = Path(folder) / "book.txt", Path(folder) / "config.toml"
            book.write_text("\n".join(f"第{day}天，" + "他走了很远的路，她在家里等他回来。" * 20 for day in "一二三四五"), encoding="utf-8")
            config.write_text("batch_chars = 400\n", encoding="utf-8")

            def run(command, *arguments):
                output = io.StringIO()
                with patch.object(pipeline, "provider_backend", lambda *_: Backend()), \
                        redirect_stdout(output), redirect_stderr(io.StringIO()):
                    self.assertEqual(cli([command, "--json-events", "--no-auto-glossary", "--config", str(config), "--force",
                                          *arguments, str(book)]) or 0, 0, output.getvalue())
                return next((event for event in map(json.loads, output.getvalue().splitlines())
                             if event["event"] == "projection"), None)

            projection = run("sample")
            self.assertEqual((projection["input_tokens"], projection["output_tokens"]), (5000, 1500))
            self.assertIn("примерно 5 тыс. токенов на входе и 1,5 тыс. на выходе. Проба охватила 20 % текста.", projection["message"])
            # A part of this sample comes from the cache, so its tokens say nothing about the book.
            self.assertIsNone(run("sample", "--batches", "2"))
            self.assertIsNone(run("translate"))
