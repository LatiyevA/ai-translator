"""Round 273: words torn by spaces, quotations inside quotations and numbers as Russian books print them."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.pipeline import _doubts, _tidy


class PrintedTextTests(TestCase):
    def test_repairs(self):
        for text, wanted in (
            ("Кто -то пришёл, где - нибудь ждут.", "Кто-то пришёл, где-нибудь ждут."), ("Из - за дождя и из -под стола.", "Из-за дождя и из-под стола."),
            ("— Ха - ха - ха! Хе -хе.", "— Ха-ха-ха! Хе-хе."), ("Стой!!!!! Что??????", "Стой!!! Что???"),
            ("«Он сказал: «Иди» и ушёл».", "«Он сказал: „Иди“ и ушёл»."), ("«Он читал «Сон» вслух»", "«Он читал „Сон“ вслух»"), ("Он ушёл..", "Он ушёл…"), ("Он сказал: —Иди.", "Он сказал: — Иди."),
            ("Ему дали 1000000 юаней и 25000 коней.", "Ему дали 1\u00a0000\u00a0000 юаней и 25\u00a0000 коней."),
            ("Ростом 1.75 метра, весом 80.5 кг, 3.5 %.", "Ростом 1,75 метра, весом 80,5 кг, 3,5 %."),
            ("Было -5 градусов, потом -12.5 °C.", "Было −5 градусов, потом −12.5 °C."), ("В 1937-1945 годах.", "В 1937–1945 годах."),
        ):
            with self.subTest(text):
                self.assertEqual(_tidy(text, "他走了。", []), wanted)
                self.assertEqual(_tidy(wanted, "他走了。", []), wanted)

    def test_what_stays(self):
        for text in (
            "Он — то есть я — ушёл.", "Что — то и это.", "Он ушёл, и т. д..", "Позвоните 13800138000 завтра.", "Код №100000 верен.", "Версия 3.5 вышла.",
            "В 10.30 утра.", "Через 5-6 дней.", "Стой!!! Что?!", "Счёт 1000 юаней.", "«Да» и «нет».", "А?.. Да!..", "О-о-о, ха-ха.", "Дата 1937-07-07.",
            "Из дома - за город".replace(" - ", " — "),
        ):
            with self.subTest(text):
                self.assertEqual(_tidy(text, "他走了。", []), text)

    def test_prepositions_before_a_cluster(self):
        for text, wanted in (
            ("Иди к мне с всеми. С мной? О мне!", "Иди ко мне со всеми. Со мной? Обо мне!"), ("Над мной, под мной и перед мной.", "Надо мной, подо мной и передо мной."),
            ("В вторник, в время обеда, с стороны двора.", "Во вторник, во время обеда, со стороны двора."), ("в двор, в сне, в втором, с льдом", "во двор, во сне, во втором, со льдом"),
        ):
            with self.subTest(text):
                self.assertEqual(_tidy(text, "他走了。", []), wanted)
                self.assertEqual(_tidy(wanted, "他走了。", []), wanted)
        for text in ("К двору, под столом, в второстепенном деле.", "О всех и о всём.", "О, время! О время!", "с двора", "По-за к-мне"):
            with self.subTest(text):
                self.assertEqual(_tidy(text, "他走了。", []), text)

    def test_a_word_written_twice_is_noted(self):
        for source, text, noted in (("他在家。", "Он был был дома.", True), ("他在家。", "Был Был дома.", True), ("好好！", "Да да!", False), ("他慢慢走。", "Он медленно медленно шёл.", False),
                                    ("他说了什么。", "Он сказал что что-то не так.", False), ("他在家。", "Он был, был дома.", False)):
            with self.subTest(text):
                self.assertEqual(any("дважды: «" in doubt for doubt in _doubts(source, text)), noted)
