"""Round 42: rough amounts above twenty, doubled verbs with 了, list markers with a colon and two-digit years
no longer reject correct translations."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator.cli import main as cli
from ai_translator.numerals import numeric_contradiction, numeric_verdict
from ai_translator.pipeline import _SameSource

from test_translator import FakeCodex


class NumeralTests(TestCase):
    def test_a_rough_amount_counts_from_the_round_number_before_it(self):
        for source, translation in (("二十七八", "27–28"), ("三十五六", "35-36"), ("一百七八", "170–180"),
                                    ("十七八", "17–18"), ("七八十", "70–80"), ("两三百", "200–300")):
            with self.subTest(source=source):
                self.assertIs(numeric_verdict(source, translation), True)
                self.assertFalse(numeric_contradiction(source, f"Лет {translation}"))
        # The digits glued into one number are not a reading of it.
        self.assertIsNot(numeric_verdict("二十七八", "98"), True)
        self.assertIs(numeric_verdict("二十七八", "26–27"), None)

    def test_a_list_marker_may_keep_its_colon(self):
        for source, translation in (("一：", "1:"), ("二:", "2:"), ("一：", "1."), ("（三）", "(3)")):
            with self.subTest(source=source, translation=translation):
                self.assertIs(numeric_verdict(source, translation), True)
        self.assertIs(numeric_verdict("一：", "2:"), False)

    def test_a_two_digit_year_may_be_written_in_full(self):
        for source, translation in (("九八年", "1998"), ("〇八年", "2008"), ("零八年", "2008"), ("九八年", "98"),
                                    ("一九九八年", "1998"), ("九八年三月", "03.1998")):
            with self.subTest(source=source, translation=translation):
                self.assertIs(numeric_verdict(source, translation), True)
        self.assertFalse(numeric_contradiction("九八年", "1998 год"))
        self.assertTrue(numeric_contradiction("九八年", "1997 год"))
        # A year written in full keeps only its own reading.
        self.assertIs(numeric_verdict("一九九八年", "2098"), False)


class DoubledVerbTests(TestCase):
    def test_a_doubled_verb_with_or_without_le_says_the_same_thing(self):
        for first, second in (("他点了点头，没有再说什么。", "他点点头，没有再说什么。"),
                              ("她摇了摇头，转身离开了房间。", "她摇摇头，转身离开了房间。"),
                              ("他笑了笑，什么也没有回答。", "他笑笑，什么也没有回答。")):
            with self.subTest(first=first):
                self.assertTrue(_SameSource.same(first, second))
        # 了 elsewhere still marks a different statement.
        self.assertFalse(_SameSource.same("他点头了，没有再说什么。", "他点头，没有再说什么。"))


class EndToEndTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        self.source = self.directory / "Book.txt"
        FakeCodex.calls = []
        FakeCodex.stop_after = None
        fake = patch("ai_translator.pipeline.Codex", FakeCodex)
        fake.start()
        self.addCleanup(fake.stop)

    def test_the_translation_accepts_both_lines_and_the_rough_age(self):
        self.source.write_text("他点了点头，没有再说什么。\n\n他点点头，没有再说什么。\n\n二十七八\n", encoding="utf-8")
        answers = {"他点了点头，没有再说什么。": "Он кивнул и больше ничего не сказал.",
                   "他点点头，没有再说什么。": "Он кивнул и больше ничего не сказал.", "二十七八": "27–28"}

        def complete(provider, model, instructions, data, schema):
            payload = json.loads(data)
            FakeCodex.calls.append((model, payload))
            return {"translations": [{"id": block["id"], "text": answers[block["text"]]}
                                     for block in payload["blocks"]]}

        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(FakeCodex, "complete", complete), redirect_stdout(stdout), redirect_stderr(stderr):
            status = cli(["translate", str(self.source), "--no-auto-glossary"])
        self.assertEqual(status, 0, stderr.getvalue())
        self.assertEqual(len(FakeCodex.calls), 1)
        self.assertIn("27–28", (self.directory / "Book.ru.txt").read_text(encoding="utf-8"))
