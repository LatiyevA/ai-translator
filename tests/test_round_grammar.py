import unittest

from ai_translator.excerpts import doubt_kind
from ai_translator.grammar import disagreement
from ai_translator.pipeline import paragraph_doubts

_SLIPS = """
Он улыбнулась.
Она ушёл.
Они ушёл.
Он сказала, что не знает.
Она сел и отпила чаю.
Его сестра был красивой.
Его отец умерла.
Он взял меч в свой рука.
Он пошёл вместе с она.
Вошли три человек.
Вошли пять человека.
Два девушки смеялись.
Он был высокая.
Она был высокий.
Он подумал-подумал и и ушёл.
Он подошёл к к двери.
Он был в в доме.
Куда ты идёте?
Куда вы идёшь?
Я не знает.
Он знаю.
Мы идёт.
Она тихо сказал ему.
Они посмотрел на него.
Он не могут уйти.
Мой сестра здесь.
Моя брат пришёл.
Старик умерла.
Девушка улыбнулся.
В зале было двадцать человека.
Они все ушёл.
Она молчал.
Я пойдёт с тобой.
Ты знает его?
"""
_RIGHT = """
Он был подумал? Он было подумал уйти, но остался.
Они сил не жалели.
Она правил не знала.
Он правила знал наизусть.
Мы стол накрыли в саду.
Он сигнала не заметил.
После она ушла.
Она генерал, а не служанка.
Мастер улыбнулась и налила чаю.
Врач сказала, что всё в порядке.
В пять дня они выехали.
Она кинжал спрятала в рукав.
Перейти на вы? Нет, на ты.
Я, может, пойду.
Он Гаврила сын Петров.
Часа в два девочки уснули.
Он масла не ел.
Мы отчёт сдали вовремя.
Вы лишь тень.
Она лишь кивнула.
Каждый из них молчал.
Он и она пошли вместе.
Он зла не держал.
Она сказала, что он ушёл, а она осталась.
Ни он, ни она не ответили.
Они были друзьями, он умел шутить, она смеялась.
Кто они и что им нужно?
Мы идём, вы идёте, они идут, ты идёшь.
Она всё ещё была молода, он всё ещё был зол.
Он ей: ушла бы ты.
"""


class GrammarTests(unittest.TestCase):
    """Weaker models lose the gender and the number of a word on the way."""

    def test_slips(self) -> None:
        for line in _SLIPS.strip().splitlines():
            with self.subTest(line=line):
                self.assertIsNotNone(disagreement(line))

    def test_right_words(self) -> None:
        for line in _RIGHT.strip().splitlines():
            with self.subTest(line=line):
                self.assertIsNone(disagreement(line))

    def test_the_first_slip_is_quoted(self) -> None:
        doubts = paragraph_doubts("他走了，她说。", "Он\u00a0ушла, и она сказал это тихо.")
        self.assertEqual([("grammar", "Слова не согласуются: «Он ушла».")], [(doubt_kind(doubt), str(doubt)) for doubt in doubts])


if __name__ == "__main__":
    unittest.main()
