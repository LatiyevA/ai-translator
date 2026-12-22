"""Amounts in taels: a final 两 after a unit is the measure word, not the digit two."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from test_round_latin_answers import answer, piece

from ai_translator.pipeline import InvalidAnswer, _translations


class TaelTests(TestCase):
    def test_taels_after_a_unit_are_the_round_amount(self):
        for source, text in (("五百两！", "500 лянов!"), ("一千两！", "1000 лянов!"), ("一万两", "10 000"),
                             ("第五章 一万两黄金", "Глава пятая. 10 000 лянов золота")):
            with self.subTest(source=source, text=text):
                self.assertEqual(_translations(answer(text), [piece(source)]), [text])

    def test_a_wrong_amount_is_still_refused(self):
        for source, text in (("五百两！", "502 ляна!"), ("五百两", "520")):
            with self.subTest(text=text), self.assertRaisesRegex(InvalidAnswer, "Число"):
                _translations(answer(text), [piece(source)])
