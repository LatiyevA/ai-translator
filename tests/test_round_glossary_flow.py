"""Glossary flow: terms with control characters, a sample without Chinese text, clearer file messages."""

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
from ai_translator.pipeline import load_glossary, parse_glossary
from ai_translator.provider import Usage


class GlossaryBackend:
    entries: list = []

    def __init__(self, timeout):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        if "entries" in json.dumps(schema):
            return {"entries": self.entries}
        return {"translations": [{"id": block["id"], "text": "Он пришёл."} for block in payload["blocks"]]}


class GlossaryFlowTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()

    def run_command(self, *arguments):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: GlossaryBackend(timeout)), \
                redirect_stdout(stdout), redirect_stderr(stderr):
            status = cli([*map(str, arguments)])
        return status, stdout.getvalue() + stderr.getvalue()

    def test_a_saved_glossary_can_be_loaded_again(self):
        book = self.folder / "book.txt"
        book.write_text("哈\x0b利走了。\n\n赫敏来了。\n", encoding="utf-8")
        GlossaryBackend.entries = [{"zh": "哈\x0b利", "ru": "Гарри"}, {"zh": "赫敏", "ru": "Гермиона"}]
        output = self.folder / "terms.json"
        status, text = self.run_command("glossary", book, "-o", output)
        self.assertEqual(status, 0, text)
        self.assertEqual(load_glossary(output), {"赫敏": "Гермиона"})

    def test_a_sample_without_chinese_text_does_not_speak_of_a_book(self):
        book = self.folder / "book.txt"
        book.write_text("Just English here.\n", encoding="utf-8")
        status, text = self.run_command("sample", book, "--save-glossary", self.folder / "g.json")
        self.assertEqual(status, 0, text)
        self.assertIn("Проба не записана, сохранён только глоссарий.", text)

    def test_messages_name_what_is_wrong_in_the_file(self):
        for content, message in (
                ('{"哈利": "Гарри", " 哈利 ": "Г"}', "совпадают без пробелов по краям"),
                ('{"哈利": {"ru": "Гарри", "aliases": [" 哈利"]}}', "повторяет сам термин"),
                ('{"哈利": "Га\\u0001рри"}', "недопустимый управляющий символ"),
                ('{"哈利": {"ru": "Га\\u0001рри"}}', "недопустимый управляющий символ"),
                ('{"哈利": {"ru": "Гарри", "forms": ["Г\\u0001"]}}', "поле forms содержит недопустимый"),
                ('{"哈利": "Гарри", "波特": {"ru": "Поттер", "aliases": ["哈利"]}}', "повторяется у '哈利' и '波特'")):
            with self.subTest(content=content), self.assertRaisesRegex(ValueError, message):
                parse_glossary(content)
