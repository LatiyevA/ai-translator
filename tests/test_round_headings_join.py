"""Round 37: numbers in a chapter title are not the chapter number, split parts join before closing marks, sample hints."""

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
from ai_translator.numerals import numeric_contradiction
from ai_translator.pipeline import _join_parts
from ai_translator.provider import Usage


class Backend:
    answers: dict = {}

    def __init__(self, timeout):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        stage = "edit" if "draft" in payload else "translate"
        return {"translations": [{"id": block["id"], "text": Backend.answers[stage].get(block["text"], "Он ушёл.")}
                                 for block in payload["blocks"]]}


def run(*arguments):
    stdout, stderr = io.StringIO(), io.StringIO()
    with patch.object(pipeline, "provider_backend", lambda name, timeout: Backend(timeout)), \
            redirect_stdout(stdout), redirect_stderr(stderr):
        status = cli(list(arguments))
    return status, stdout.getvalue() + stderr.getvalue()


class HeadingTests(TestCase):
    def test_numbers_of_the_title_may_come_first(self):
        for source, translation in (("第一卷 第三章 风起", "Том первый. Глава 3. Ветер"),
                                    ("第三章 一九四五年", "Глава третья. 1945 год"),
                                    ("第十二章 风起（一）", "Глава двенадцатая. Ветер (1)"),
                                    ("第五章 三个人", "Глава пятая. 3 человека")):
            with self.subTest(source=source):
                self.assertFalse(numeric_contradiction(source, translation))

    def test_a_wrong_chapter_number_is_still_caught(self):
        self.assertTrue(numeric_contradiction("第十二章 风起", "Глава 13. Сотня лет назад"))
        self.assertTrue(numeric_contradiction("第十二章 风起（一）", "Глава 13. Ветер (1)"))

    def test_a_book_opening_with_a_volume_and_a_chapter_is_translated(self):
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        book = folder / "book.txt"
        book.write_text("第一卷 第三章 风起\n\n他走了。\n", encoding="utf-8")
        Backend.answers = {"translate": {"第一卷 第三章 风起": "Том первый. Глава 3. Ветер"}}
        status, output = run("translate", "--no-auto-glossary", "-o", str(folder / "out.txt"), str(book))
        self.assertEqual(status, 0, output)
        self.assertTrue((folder / "out.txt").read_text(encoding="utf-8").startswith("Том первый. Глава 3. Ветер"))


class JoinTests(TestCase):
    def test_a_part_opening_with_a_closing_mark_gets_no_space(self):
        self.assertEqual(_join_parts(["Она сказала: «Пойдём.", "»"]), "Она сказала: «Пойдём.»")
        self.assertEqual(_join_parts(["Он ушёл.", "", "Она осталась."]), "Он ушёл. Она осталась.")
        self.assertEqual(_join_parts(["Он сказал:", '"Пойдём."']), 'Он сказал: "Пойдём."')


class SampleHintTests(TestCase):
    def test_a_sample_with_kept_drafts_suggests_proofreading(self):
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        book = folder / "book.txt"
        book.write_text("他走了。\n", encoding="utf-8")
        Backend.answers = {"translate": {}, "edit": {"他走了。": ""}}
        status, output = run("sample", "--no-auto-glossary", "--edit", "-o", str(folder / "sample.txt"), str(book))
        self.assertEqual(status, 0, output)
        self.assertIn("--retry-kept-drafts", output)
        self.assertIn("Укажите --proofreading", output)
        status, output = run("sample", "--no-auto-glossary", "--edit", "--proofreading", "--force", "-o", str(folder / "sample.txt"), str(book))
        self.assertEqual(status, 0, output)
        self.assertIn("оставлен черновик 1", output)
