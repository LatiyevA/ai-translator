"""Speech and the story around it are compared each with its own translation, and general oppositions of the new axes."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.pipeline import paragraph_doubts
from ai_translator.sentences import paired_sentences
from ai_translator.spoken import spoken_apart


class ApartTests(TestCase):
    def test_the_dash_and_the_quotes(self):
        source = "“别动！”枪口抵在后腰上。林队却笑了：“兄弟，保险没开。”"
        for translation in ("— Не двигаться! — В поясницу упёрлось дуло. Но капитан Линь усмехнулся: — Приятель, ты с предохранителя не снял.",
                            "«Не двигаться!» В поясницу упёрлось дуло. Но капитан Линь усмехнулся: «Приятель, ты с предохранителя не снял»."):
            with self.subTest(translation[:3]):
                pairs = spoken_apart(source, translation)
                self.assertEqual([one for one, _ in pairs], ["别动！", "兄弟，保险没开。", "枪口抵在后腰上。林队却笑了："])
                self.assertEqual([other.strip(" .") for _, other in pairs][:2], ["Не двигаться!", "Приятель, ты с предохранителя не снял"])

    def test_the_speaker_may_change_sides(self):
        self.assertEqual(spoken_apart("他低声说：“走吧。”", "— Пойдём, — тихо сказал он."), (("走吧。", "Пойдём,"), ("他低声说：", "тихо сказал он.")))

    def test_a_talk_without_a_story(self):
        pairs = spoken_apart("“你去吗？”“不去。”“为什么？”", "— Ты идёшь? — Нет. — Почему?")
        self.assertEqual(pairs, (("你去吗？", "Ты идёшь?"), ("不去。", "Нет."), ("为什么？", "Почему?")))

    def test_what_is_not_sure_is_not_taken_apart(self):
        for source, translation in (("他说的“朋友”是谁？", "Кто этот его «друг»?"), ("他走了。", "Он ушёл."), ("“好。”他说。“走。”", "— Хорошо, пошли."),
                                    ("“走。”", "Он велел идти."), ("“" + "走”“" * 40 + "走”", "— Иди. " * 41)):
            with self.subTest(source[:10]):
                self.assertEqual(spoken_apart(source, translation), ())

    def test_figures_show_which_sentence_is_which(self):
        source = "电梯门在十七楼打开，走廊尽头的灯忽明忽暗。他数着门牌号往前走，1703、1705……最后停在1709门口。"
        translation = "Лифт выпустил его на семнадцатом этаже. В дальнем конце коридора мигала лампа. Он шёл, сверяясь с табличками: 1703, 1705… и наконец остановился у 1709."
        self.assertIn("мигала лампа", paired_sentences(source, translation)[0][1])


WRONG = """大夫捋着胡子笑道：“恭喜恭喜。”满屋子的人顿时喜笑颜开。|Лекарь огладил бороду: — Поздравляю. — Все в комнате так и сникли.
皇帝搁下朱笔，淡淡道：“准了。”老臣这才敢抬手擦汗。|Император отложил кисть и бесстрастно обронил: «Отказать». Лишь теперь старый сановник осмелился утереть пот.
他从不解释，也从不道歉。|Он вечно объяснялся и просил прощения.
走廊尽头的灯忽明忽暗。|В конце коридора ровно горела лампа.
舱内的重力骤然消失。|Тяжесть в отсеке вернулась.
城门外排起了长龙。|За городскими воротами не было ни души.
巷口那棵老槐树倒了。|У входа в переулок посадили старую софору.
他被公司辞退了。|В компании его повысили.
他气得直拍桌子。|Он добродушно хохотал.
他们从小形影不离。|Они с детства враждовали.
他这辈子省吃俭用。|Всю жизнь он сорил деньгами.
他饿着肚子上了路。|Он отправился в путь сытым.
他累得说不出话来。|Он был бодр и полон сил.
他们在山里迷路了。|В горах они уверенно шли знакомой дорогой.
县令决定从轻发落。|Уездный начальник решил казнить его без пощады.""".splitlines()
RIGHT = """他从不迟到。|На него всегда можно положиться: он приходит минута в минуту.
他们原本是仇人，如今却成了朋友。|Когда-то они враждовали, а теперь подружились.
他竖起大拇指。|Он показал большой палец.
孩子哭闹了一整夜，天快亮才睡着。|Ребёнок капризничал всю ночь и угомонился лишь под утро.
他摆了个地摊，卖自己炼的丹药，没想到一上午就被抢光了。|Он разложил товар прямо на земле: пилюли собственной выделки. Кто бы мог подумать, что их расхватают за одно утро.
“三千两，一文都不能少。”掌柜伸出三根手指晃了晃。青年咬咬牙，摸出一张银票拍在柜上。|— Три тысячи лянов, и ни медяком меньше. — Хозяин помахал тремя пальцами. Молодой человек, скрепя сердце, припечатал вексель к прилавку.
“你迟到了。”“才两分钟！”杀手擦着枪，头也不抬。|— Опоздала. — Всего-то на две минуты! — Киллер протирал пистолет, не поднимая головы.
两人对视一眼，都笑了。|Они переглянулись и вдруг рассмеялись.""".splitlines()


class OppositionTests(TestCase):
    def test_the_contrary_is_told(self):
        for line in WRONG:
            with self.subTest(line):
                self.assertTrue(paragraph_doubts(*line.split("|")))

    def test_a_right_translation_is_left_in_peace(self):
        for line in RIGHT:
            with self.subTest(line):
                self.assertEqual(paragraph_doubts(*line.split("|")), [])
