"""Names that the model writes otherwise than Russian books do are put right before the translation."""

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


class Backend:
    def __init__(self):
        self.usage = Usage()
        self.asked: list[dict] = []

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        if "entries" in schema["properties"]:
            return {"entries": [{"zh": "陈伟", "ru": "Чен Вей"}, {"zh": "徐峰", "ru": "Сю Фенг"}, {"zh": "白龙", "ru": "Белый Дракон"}]}
        self.asked.append(payload["glossary"])
        return {"translations": [{"id": block["id"], "text": "Чэнь Вэй и Сюй Фэн увидели Белого Дракона."} for block in payload["blocks"]]}


class RespelledTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.book = self.folder / "book.txt"
        self.book.write_text("陈伟和徐峰看见了白龙。\n", encoding="utf-8")

    def run_cli(self, *arguments):
        output, backend = io.StringIO(), Backend()
        with patch.object(pipeline, "provider_backend", lambda *_: backend), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", str(self.book), "--force", *arguments]) or 0, 0, output.getvalue())
        return output.getvalue(), backend.asked

    def test_the_translation_gets_the_usual_names(self):
        text, asked = self.run_cli()
        self.assertEqual([{"陈伟": "Чэнь Вэй", "徐峰": "Сюй Фэн", "白龙": "Белый Дракон"}], asked)
        self.assertIn("Имена записаны так, как принято в русских книгах: 陈伟 «Чен Вей» → «Чэнь Вэй»; 徐峰 «Сю Фенг» → «Сюй Фэн».", text)
        self.assertNotIn("Проверьте имена", text)
        # The answer is stored as it was mended.
        text, asked = self.run_cli()
        self.assertEqual(([], False), (asked, "Имена записаны" in text))

    def test_names_of_a_known_book_and_of_earlier_answers_stay(self):
        config = self.folder / "c.toml"
        config.write_text('fandom = "Известная книга"\n', encoding="utf-8")
        self.assertEqual("Чен Вей", self.run_cli("--config", str(config))[1][0]["陈伟"])
        with patch.object(pipeline, "name_doubts", lambda *_: []):
            self.assertEqual("Чен Вей", self.run_cli()[1][0]["陈伟"])
        text, asked = self.run_cli()
        self.assertEqual([], asked)
        self.assertIn("Проверьте имена, которые собрала модель: 陈伟 «Чен Вей», обычно пишут «Чэнь Вэй»", text)

    def test_a_surname_of_the_user_stays(self):
        names = self.folder / "names.json"
        names.write_text(json.dumps({"陈老": "Старый Чен", "陈风": "Чен Фен"}, ensure_ascii=False), encoding="utf-8")
        self.assertEqual({"陈伟": "Чен Вей", "徐峰": "Сюй Фэн", "白龙": "Белый Дракон"}, self.run_cli("--glossary", str(names))[1][0])
