"""Round 270: a place or a person with a Russian name of its own, 北京 as «Бэйцзин»."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.known_names import _KNOWN, known_names


def known_name_doubt(source, text, approved=()):
    return next(map(str, known_names(source, text, approved)), None)


class KnownNamesTests(TestCase):
    def test_the_usual_name_is_told(self):
        for source, text, wanted in (
            ("他去了北京。", "Он уехал в Бэйцзин.", "北京 по-русски «Пекин», а в переводе «Бэйцзин»."),
            ("他从南京来。", "Он приехал из Наньцзина.", "по-русски «Нанкин», а в переводе «Наньцзина»."),
            ("陝西人。", "Человек из Шаньси.", "陝西 по-русски «Шэньси»"),
            ("山西的醋。", "Уксус из Шэньси.", "山西 по-русски «Шаньси»"),
            ("蒋介石走了。", "Цзян Цзеши ушёл.", "«Чан Кайши», а в переводе «Цзян Цзеши»."),
            ("内蒙古草原。", "Степи Нэймэнгу.", "«Внутренняя Монголия»"),
            ("天津的包子。", "Пирожки из Тяньцзина.", "«Тяньцзинь»"),
            ("他在北京。", "Он в Бэйцзине.", "а в переводе «Бэйцзине»."), ("四川人。", "Люди из Сичуани.", "«Сычуань»"),
            ("孔子说。", "Кун-цзы сказал.", "«Конфуций»"),
        ):
            with self.subTest(source):
                self.assertIn(wanted, known_name_doubt(source, text) or "")

    def test_what_is_right(self):
        for source, text in (
            ("他去了北京。", "Он уехал в Пекин."), ("他去了北京。", "Он уехал в столицу."), ("他来了。", "Он приехал из Бэйцзина."),
            ("从山西到陕西。", "Из Шаньси в Шэньси."), ("天津的包子。", "Пирожки из Тяньцзиня."), ("他在天津。", "Он в Тяньцзине."), ("西安的城墙。", "Стены Сианя."),
            ("成都很热。", "В Чэнду жарко."), ("长江的水。", "Воды Янцзы."), ("四川人。", "Сычуанец."), ("深圳。", "Из Шэньчжэня."), ("青岛啤酒。", "Пиво «Циндао»."),
        ):
            with self.subTest(source, text=text):
                self.assertIsNone(known_name_doubt(source, text))
        self.assertIsNone(known_name_doubt("他去了北京。", "Он уехал в Бэйцзин.", {"北京": "Бэйцзин"}))
        self.assertIsNone(known_name_doubt("陝西人。", "Человек из Шаньси.", {"陕西": "Шаньси"}))

    def test_no_usual_name_is_among_the_others(self):
        for original, _, usual, others in _KNOWN:
            for text in (usual, f"{usual}а", f"{usual[:-1]}я", f"{usual[:-1]}и", f"{usual}ом"):
                with self.subTest(original, text=text):
                    self.assertFalse([word for word, forms in others if forms.fullmatch(text)])
