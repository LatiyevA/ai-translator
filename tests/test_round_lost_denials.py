"""Denials that a translation has turned into statements: 她不想走 as «Она хотела уйти»."""

from unittest import TestCase

from ai_translator.excerpts import doubt_kind
from ai_translator.negations import lost_negation
from ai_translator.pipeline import _doubts
from ai_translator.proofreading import Proofreading

_LOST = """
她不想走。|Она хотела уйти.
他不能说话。|Он мог говорить.
我不会骗你。|Я тебя обману.
他没睡。|Он спал.
不行。|Можно.
他不在家。|Он дома.
这不是真的。|Это правда.
她不认识他。|Она его знала.
他没有回答。|Он ответил.
我不怕你。|Я тебя боюсь.
他不喜欢她。|Она ему нравилась.
门没锁。|Дверь была заперта.
他没有钱。|У него были деньги.
没人知道。|Все знали.
她没哭。|Она заплакала.
我不同意。|Я согласен.
他没来。|Он пришёл.
别走！|Уходи!
不要动！|Двигайся!
他从不喝酒。|Он всегда пьёт.
他没吃饭。|Он поел.
我没忘。|Я забыл.
他不记得了。|Он всё помнил.
她没注意到他。|Она его заметила.
这菜不好吃。|Очень вкусно.
他没醒。|Он проснулся.
我没时间。|У меня есть время.
我不需要你。|Ты мне нужен.
他没成功。|Ему удалось.
我们没赢。|Мы победили.
"""
_KEPT = """
他不想让人知道。|Он хотел скрыть это.
她不想说话。|Говорить ей хотелось меньше всего.
他不想死。|Он хотел жить.
我不想再见到他。|Видеть его больше не хочу.
他不能动弹。|Он мог лишь моргать.
我不能告诉你。|Это секрет.
她不愿意离开。|Она хотела остаться.
我不会骗你。|Поверь мне.
他一夜没睡。|Всю ночь он глаз не сомкнул.
他没睡醒。|Он ещё спал на ходу.
他三天没吃东西了。|Он голодал третий день.
不行！|Нет!
我没忘记你的生日。|Я помню про твой день рождения.
他没注意到我。|Он прошёл мимо.
不必客气。|Пожалуйста.
不需要解释。|Обойдёмся без объяснений.
她没变。|Она осталась прежней.
我没时间了。|Я опаздываю.
他不记得自己怎么回的家。|Дорога домой выпала из памяти.
我不想走，我想留下。|Я хочу остаться, уходить не хочу.
他不肯认输。|Он хотел драться до конца.
不能再等了。|Пора!
他没钱，可他有朋友。|Денег у него не водилось, зато были друзья.
无法形容。|Словами не передать.
他没输，也没赢。|Вышла ничья.
"""


class LostDenialTests(TestCase):
    def test_a_statement_in_place_of_a_denial_is_told(self):
        for line in _LOST.strip().splitlines():
            with self.subTest(line):
                self.assertIsNotNone(lost_negation(*line.split("|")))

    def test_the_same_said_without_a_denial_is_left_alone(self):
        for line in _KEPT.strip().splitlines():
            with self.subTest(line):
                self.assertIsNone(lost_negation(*line.split("|")))

    def test_the_kind_of_a_doubt_is_told(self):
        for source, translation, kind in (
            ("她不想走。", "Она хотела уйти.", "meaning_changed"), ("一只猫。", "Собака.", "meaning_changed"), ("她笑了。", "Он улыбнулся.", "meaning_changed"),
            ("他花了三十元。", "Он потратил тридцать долларов.", "number_changed"), ("他走了十里路。", "Он прошёл десять километров.", "number_changed"),
            ("“走吧。”", "Пойдём.", "speech_lost"), ("他来了。", "Он пришёл, пришёл, «да.", "unverified"),
        ):
            with self.subTest(source):
                self.assertEqual({doubt_kind(reason) for reason in _doubts(source, translation)}, {kind})
                self.assertIn(kind, Proofreading.ATTENTION)
