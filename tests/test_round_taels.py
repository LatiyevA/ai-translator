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


class HeadingNumberTests(TestCase):
    def test_years_times_and_rhymes_in_a_chapter_title(self):
        for source, text in (("第一章 九八年的夏天", "Глава первая. Лето 1998 года"),
                             ("第三章 晚上八点", "Глава третья. 20:00"),
                             ("第三章 七七四十九天", "Глава третья. 49 дней"),
                             ("第二节课下午三点开始。", "Второй урок начинается в 15:00."),
                             ("第一节课上了半小时。", "Первый урок длился 30 минут.")):
            with self.subTest(source=source):
                self.assertEqual(_translations(answer(text), [piece(source)]), [text])

    def test_a_wrong_chapter_number_is_still_refused(self):
        for source, text in (("第十二章 风起", "Глава 13. Поднялся ветер"),
                             ("第二节 开始", "Раздел 3. Начало"), ("第一章 九八年的夏天", "Глава 2. Лето 1998 года")):
            with self.subTest(source=source), self.assertRaisesRegex(InvalidAnswer, "Число"):
                _translations(answer(text), [piece(source)])


class SameTranslationTests(TestCase):
    def test_blocks_that_differ_only_in_digits_need_their_own_translations(self):
        sources = ["叮！恭喜宿主完成任务，获得灵石100块。", "叮！恭喜宿主完成任务，获得灵石500块。"]
        text = "Дзинь! Поздравляем, задание выполнено, получено 100 духовных камней."
        with self.assertRaises(InvalidAnswer):
            _translations(answer(text, text), [piece(source) for source in sources])
        same = ["叮！恭喜宿主完成任务。", "叮！恭喜宿主完成任务。"]
        text = "Дзинь! Поздравляем, задание выполнено."
        self.assertEqual(_translations(answer(text, text), [piece(source) for source in same]), [text, text])


class NumberFormTests(TestCase):
    def test_number_signs_midnight_dotted_times_and_rough_hours(self):
        for source, text in (("一号", "№ 1"), ("三号！", "№ 3!"), ("晚上十二点", "24:00"), ("晚上十二点", "0:00"),
                             ("十点一刻", "10.15"), ("十点一刻", "10:15"), ("下午三四点", "В 3–4 часа дня")):
            with self.subTest(source=source, text=text):
                self.assertEqual(_translations(answer(text), [piece(source)]), [text])
        for source, text in (("一号", "№ 2"), ("十点一刻", "10.30"), ("晚上十二点", "12:00")):
            with self.subTest(source=source, text=text), self.assertRaisesRegex(InvalidAnswer, "Число"):
                _translations(answer(text), [piece(source)])

    def test_a_wrong_month_in_a_sentence_is_refused(self):
        with self.assertRaisesRegex(InvalidAnswer, "Число"):
            _translations(answer("15 апреля шёл дождь."), [piece("三月十五日那天，下着雨。")])
        for text in ("15 марта шёл дождь.", "В тот день, пятнадцатого марта, шёл дождь."):
            with self.subTest(text=text):
                self.assertEqual(_translations(answer(text), [piece("三月十五日那天，下着雨。")]), [text])
        text = "С марта по май он ждал."
        self.assertEqual(_translations(answer(text), [piece("从三月到五月他一直在等。")]), [text])
