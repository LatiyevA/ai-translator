"""Measures with digits after the unit, and days known by the digits of their date."""

import _isolation  # noqa: F401

import unittest

from ai_translator.numerals import numeric_contradiction, numeric_verdict


class MeasureTests(unittest.TestCase):
    def test_digits_after_the_unit_are_the_fraction(self):
        for source, target in (("三十八度五", "38,5"), ("三十八度五。", "38,5°"), ("一米七五", "1,75"), ("一米七五", "175"),
                               ("一米八", "180"), ("三块五", "3,50"), ("三塊五", "3,5")):
            with self.subTest(source=source, target=target):
                self.assertIs(numeric_verdict(source, target), True)

    def test_another_fraction_is_another_value(self):
        for source, target in (("三十八度五", "38,3"), ("一米七五", "1,57"), ("三块五", "5,3")):
            with self.subTest(source=source, target=target):
                self.assertIs(numeric_verdict(source, target), False)


class DateNameTests(unittest.TestCase):
    def test_a_day_known_by_its_digits_may_be_written_as_a_date(self):
        for source, target in (("九一八", "18 сентября"), ("一二八", "28 января"), ("一二九", "9 декабря"),
                               ("五四", "4 мая"), ("九一八", "«18 сентября»!")):
            with self.subTest(source=source, target=target):
                self.assertFalse(numeric_contradiction(source, target))

    def test_another_day_or_month_is_refused(self):
        for source, target in (("九一八", "18 августа"), ("九一八", "19 сентября"), ("一二九", "9 ноября")):
            with self.subTest(source=source, target=target):
                self.assertTrue(numeric_contradiction(source, target))


if __name__ == "__main__":
    unittest.main()
