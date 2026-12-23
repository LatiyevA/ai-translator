"""Round 193: proofreading names the paragraphs whose translation seems to have lost or gained a sentence."""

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

NUMERALS = "甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥天地玄黄"


class UnusualLengthTests(TestCase):
    def rows(self, count, sentences):
        """Every paragraph has 48 characters; ``sentences`` says how long the translation of some of them is."""
        paragraphs = [NUMERALS[index] + "山风吹过了门前老树他想起许多年以前那个下雪夜晚母亲在灯旁缝补旧衣裳窗外马蹄声渐渐远去再没有回来"[:47] + "。"
                      for index in range(count)]
        places = {text: index for index, text in enumerate(paragraphs)}

        class Backend:
            usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                return {"translations": [
                    {"id": block["id"], "text": f"Герой {places[block['text']]} "
                     + "шёл по старой дороге. " * sentences.get(places[block["text"]], 7)}
                    for block in json.loads(data)["blocks"]]}

        with TemporaryDirectory() as directory:
            book = Path(directory, "book.txt")
            book.write_text("\n".join(paragraphs), encoding="utf-8")
            output = io.StringIO()
            with patch.object(pipeline, "provider_backend", lambda *_: Backend()), \
                    redirect_stdout(output), redirect_stderr(io.StringIO()):
                self.assertEqual(cli(["translate", "--no-auto-glossary", "--proofreading", "--json-events", str(book)]) or 0, 0,
                                 output.getvalue()[-900:])
        events = map(json.loads, output.getvalue().splitlines())
        return [(event["block"], event["reason"].split(" обычного")[0], event["attention"]) for event in events
                if event["event"] == "proofreading_item" and event["status"] == "length_unusual"]

    def test_a_short_and_a_long_paragraph_are_named(self):
        self.assertEqual(self.rows(24, {3: 4, 11: 13, 15: 6, 16: 9}),
                         [(4, "Перевод заметно короче", True), (12, "Перевод заметно длиннее", True)])

    def test_a_few_paragraphs_do_not_tell_what_is_usual(self):
        self.assertEqual(self.rows(10, {3: 4}), [])
