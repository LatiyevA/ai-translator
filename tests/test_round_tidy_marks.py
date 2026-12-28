"""More slips of a model that a printed book does not have: a stop inside the quotation, „outer“ marks, 20-ый."""

from unittest import TestCase

from ai_translator.pipeline import _tidy

SPOKEN = "“走吧。”"


class TidyMarksTests(TestCase):
    def test_marks_are_put_right(self) -> None:
        for source, text, printed in (
            ("他走了……", "Он ушёл . . .", "Он ушёл…"),
            ("他（笑）说", "Он( смеясь )сказал", "Он (смеясь) сказал"),
            (SPOKEN, "„Пошли!“", "«Пошли!»"),
            ("他说", "Книга „Сон“ и „Мир“", "Книга «Сон» и «Мир»"),
            ("“你好！”", "<<Привет!>>", "«Привет!»"),
            ("啊——", "А--", "А—"),
            ("他走", "он--она", "он — она"),
            ("他说：“好。”她笑了。", "Он сказал: «Хорошо.» Она улыбнулась.", "Он сказал: «Хорошо». Она улыбнулась."),
            (SPOKEN, "«Да.»", "«Да»."),
            (SPOKEN, "«Пошли.» — сказал он.", "«Пошли», — сказал он."),
            (SPOKEN, "«Пойдём.», — сказал он.", "«Пойдём», — сказал он."),
            (SPOKEN, "— Пошли.- сказал он.", "— Пошли, — сказал он."),
            (SPOKEN, "— Пошли!- крикнул он.", "— Пошли! — крикнул он."),
            ("20世纪", "20-ый век, 5-ого, 1990-ые, 7-ую", "20-й век, 5-го, 1990-е, 7-ю"),
            ("他三十多岁", "Ему за 30-ть", "Ему за 30"),
        ):
            with self.subTest(text):
                self.assertEqual(printed, _tidy(text, source, []))
                self.assertEqual(printed, _tidy(printed, source, []))

    def test_what_is_right_stays(self) -> None:
        for source, text in ((SPOKEN, "Он прочёл «и т. д.»"), (SPOKEN, "«Хорошо…» Она ушла."), (SPOKEN, "«Он сказал: „Да“». Она ушла."), ("a<<b", "a <<b>>"),
                             ("他走了。", "Он ушёл. Она осталась."), (SPOKEN, "«Идём!» Она ушла."), ("他三岁", "3-х и 5-м")):
            with self.subTest(text):
                self.assertEqual(text, _tidy(text, source, []))
