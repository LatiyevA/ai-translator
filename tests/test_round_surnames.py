"""Round 445: the surname before a title is that of the original."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.pipeline import paragraph_doubts

WRONG = (
    ("王经理来了。", "Пришёл управляющий Ли."),
    ("李小姐，请坐。", "Присаживайтесь, госпожа Чжан."),
    ("刘医生说没事。", "Доктор Чэнь сказал, что всё в порядке."),
    ("我找陈总。", "Мне нужен директор Ван."),
    ("林姑娘走了。", "Барышня Чжоу ушла."),
)
RIGHT = (
    ("王经理来了。", "Пришёл управляющий Ван."),
    ("李小姐，请坐。", "Присаживайтесь, госпожа Ли."),
    ("李青云先生到了。", "Прибыл господин Ли Цинъюнь."),
    ("司马大人走了。", "Господин Сыма ушёл."),
    ("东方先生笑了。", "Господин Дунфан усмехнулся."),
    ("陈老师和王老师都在。", "Учитель Чэнь и учитель Ван были на месте."),
    ("陈总说得对。", "Господин Чен прав."),
    ("张太太问起李先生。", "Госпожа Чжан спросила о господине Ли."),
    ("白小姐穿着白裙子。", "На барышне Бай было белое платье."),
    ("他对刘医生说，李明病了。", "Он сказал доктору Лю, что Ли Мин заболел."),
    ("高老师叫他。", "Его позвала преподавательница."),
    ("马总总是迟到。", "Господин Ма вечно опаздывает."),
    ("张家的王妈妈来了。", "Пришла матушка Ван из дома Чжанов."),
    ("林姑娘看了他一眼，没理他。", "Барышня Линь взглянула на него и промолчала."),
)


class DoubtTests(TestCase):
    def test_mistakes_are_noticed(self):
        for source, translation in WRONG:
            with self.subTest(source):
                self.assertTrue(paragraph_doubts(source, translation))

    def test_good_translations_pass(self):
        for source, translation in RIGHT:
            with self.subTest(translation):
                self.assertEqual(paragraph_doubts(source, translation), [])
