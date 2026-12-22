"""Ranges, lists and rough amounts written with Russian thousands spaces."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.numerals import numeric_verdict


class GroupedNumberTests(TestCase):
    def test_ranges_lists_and_rough_amounts_accept_thousands_spaces(self):
        for source, target in (("一万到两万", "10 000–20 000"), ("五万至十万", "50 000 – 100 000"),
                               ("一千、两千", "1 000, 2 000"), ("三四万", "30 000–40 000"),
                               ("一万到两万", "10000–20000"), ("一、二、三", "1, 2, 3")):
            with self.subTest(source=source, target=target):
                self.assertTrue(numeric_verdict(source, target))

    def test_a_wrong_value_with_thousands_spaces_is_still_refused(self):
        for source, target in (("一万到两万", "10 000–30 000"), ("一千、两千", "1 000, 3 000"),
                               ("一千、两千", "1 000 2 000")):
            with self.subTest(source=source, target=target):
                self.assertFalse(numeric_verdict(source, target))
