"""Stricter answer checks the user approved: they may reject answers the cache already holds."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.formats import read_book
from ai_translator.numerals import numeric_contradiction, numeric_source, numeric_verdict
from ai_translator.pipeline import InvalidAnswer, _entries, _translations, batches


class CheckTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()

    def group(self, text):
        source = self.directory / "book.txt"
        source.write_text(text + "\n", encoding="utf-8")
        return next(batches(read_book(source), 400))

    def answer(self, source, text, **options):
        return _translations({"translations": [{"id": 1, "text": text}]}, self.group(source), **options)

    def test_a_glossary_entry_without_letters_is_left_out(self):
        response = {"entries": [{"zh": "某人", "ru": "—"}, {"zh": "长老", "ru": "..."}, {"zh": "师父", "ru": "учитель"}]}
        self.assertEqual(_entries(response, ["某人和长老见了师父。"], {}), {"师父": "учитель"})

    def test_chinese_characters_left_in_the_translation_are_rejected(self):
        with self.assertRaisesRegex(InvalidAnswer, "остались китайские иероглифы"):
            self.answer("他慢慢地走到了门口。", "Он медленно подошёл к 门口.")
        # A character shown on purpose, in quotes or brackets, may stay.
        self.assertEqual(self.answer("他在纸上写了一个永字。", "Он написал на бумаге иероглиф «永»."),
                         ["Он написал на бумаге иероглиф «永»."])

    def test_an_answer_in_another_language_is_rejected(self):
        for text in ("He left.", "彼は去った。", "그는 떠났다."):
            with self.subTest(text=text), self.assertRaisesRegex(InvalidAnswer, "русский текст"):
                self.answer("他走了。", text)
        # A brand or a name in Latin letters alone is still a translation.
        self.assertEqual(self.answer("苹果手机", "iPhone"), ["iPhone"])

    def test_the_month_and_the_fraction_must_match(self):
        self.assertTrue(numeric_contradiction("三月十五日", "15 апреля"))
        self.assertFalse(numeric_contradiction("三月十五日", "15 марта"))
        self.assertFalse(numeric_contradiction("五月一日", "1 мая"))
        self.assertIs(numeric_verdict("三分之二", "3/2"), False)
        self.assertIs(numeric_verdict("三分之二", "2/3"), True)
        with self.assertRaisesRegex(InvalidAnswer, "Число, дата или время"):
            self.answer("三月十五日", "15 апреля")

    def test_traditional_numerals_are_read(self):
        self.assertIs(numeric_verdict("兩點", "2:00"), True)
        self.assertIs(numeric_verdict("夜裡十一點", "23:00"), True)
        self.assertIs(numeric_verdict("三萬", "30000"), True)
        self.assertTrue(numeric_source("第十二節"))
        with self.assertRaisesRegex(InvalidAnswer, "Число, дата или время"):
            self.answer("下午三點", "16:00")

    def test_a_one_character_name_inside_a_plain_word_is_not_required(self):
        strict = {"王": {"ru": "Ван", "forms": []}}
        self.assertEqual(self.answer("王子来了。", "Пришёл принц.", glossary={"王子": "принц"}, strict=strict),
                         ["Пришёл принц."])
        with self.assertRaisesRegex(InvalidAnswer, "Ван"):
            self.answer("王子来了。", "Пришёл принц.", strict=strict)
        with self.assertRaisesRegex(InvalidAnswer, "Ван"):
            self.answer("王来了。", "Пришёл принц.", glossary={"王子": "принц"}, strict=strict)
