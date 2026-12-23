"""Round 202: proofreading names the words that the model left in Latin letters."""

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

LINES = {
    "老板走了。": "Наш boss ушёл.", "老板来了。": "Пришёл Boss и сел.", "他用iPhone打电话。": "Он позвонил с iPhone.",
    "微信响了。": "Пискнул WeChat.", "第十四章风": "Глава XIV. Ветер", "他打开ＧＡＭＥ。": "Он открыл Game.", "天亮了。": "Рассвело, GPS молчал.",
}


class LatinTests(TestCase):
    def test_only_words_of_the_models_own_are_named(self):
        class Backend:
            usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                return {"translations": [{"id": block["id"], "text": LINES[block["text"]]} for block in json.loads(data)["blocks"]]}

        with TemporaryDirectory() as directory:
            book, terms = Path(directory, "book.txt"), Path(directory, "terms.json")
            book.write_text("\n".join(LINES), encoding="utf-8")
            terms.write_text(json.dumps({"微信": "WeChat"}), encoding="utf-8")
            output = io.StringIO()
            with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(io.StringIO()):
                self.assertEqual(cli(["translate", "--no-auto-glossary", "--proofreading", "--json-events",
                                      "--glossary", str(terms), str(book)]) or 0, 0, output.getvalue()[-900:])
        rows = [event for event in map(json.loads, output.getvalue().splitlines()) if event.get("status") == "latin_left"]
        self.assertEqual([(row["block"], row["remark"]) for row in rows], [(1, "Напиши «boss» по-русски."), (2, "Напиши «Boss» по-русски.")])
        self.assertIn("слово латиницей «boss», а в оригинале его нет. Таких абзацев 2.", rows[0]["reason"])
