"""Round 423: ranks, halves and how things end."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.opposites import opposite_doubt

WRONG = (
    ("他得了第一名。", "Он пришёл последним."), ("他是倒数第一。", "Он был первым."), ("一半人走了。", "Все ушли."), ("他输了一半的钱。", "Он проиграл все деньги."),
    ("他的病好了。", "Болезнь усилилась."), ("雨停了。", "Пошёл дождь."), ("燈亮了。", "Свет погас."), ("灯灭了。", "Лампа загорелась."),
    ("他醒了。", "Он заснул."), ("她睡着了。", "Она проснулась."), ("房价又涨了。", "Цены на жильё опять упали."), ("價格下跌。", "Цена выросла."),
)
RIGHT = (
    ("他考了第一名。", "Он сдал лучше всех."), ("一半的人走了。", "Половина людей ушла."), ("路走了一半，他累了。", "На полпути он устал."),
    ("话说到一半，她就哭了。", "Не договорив, она расплакалась, и все притихли."), ("病好了。", "Хворь отступила."), ("雨停了，风起了。", "Дождь кончился, поднялся ветер."),
    ("灯灭了，他点燃了蜡烛。", "Лампа погасла, и он зажёг свечу."), ("天亮了，灯灭了。", "Рассвело, фонари погасли."), ("灯亮了。", "Зажёгся свет."),
    ("他醒了过来。", "Он пришёл в себя."), ("她很快就睡着了。", "Она быстро уснула."), ("价格涨了。", "Подорожало."), ("他重病在床。", "Он лежал при смерти."),
)


class StatesTests(TestCase):
    def test_the_contrary_is_noticed(self):
        for source, translation in WRONG:
            with self.subTest(source):
                self.assertIsNotNone(opposite_doubt(source, translation))

    def test_good_translations_pass(self):
        for source, translation in RIGHT:
            with self.subTest(source):
                self.assertIsNone(opposite_doubt(source, translation))
