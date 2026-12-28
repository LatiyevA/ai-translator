"""One thing named instead of another of its kind."""

from unittest import TestCase

from ai_translator.pipeline import paragraph_doubts
from ai_translator.kinds import other_of_its_kind


class KindsTests(TestCase):
    def test_another_thing_is_told(self):
        for source, translation, found in (
                ("桌子上放着一封信。", "На столе лежала книга.", ("信", "книга")), ("森林里有狼。", "В лесу водились медведи.", ("狼", "медведи")),
                ("湖边有船。", "У моря стояли корабли.", ("湖", "моря")), ("老师给了他一支笔。", "Учитель дал ему тетрадь.", ("笔", "тетрадь")),
                ("月亮升起来了。", "Взошло солнце.", ("月亮", "солнце")), ("她脱下鞋子。", "Она сняла шляпу.", ("鞋", "шляпу")),
                ("狗在院子里叫。他打开门。", "Во дворе лаяла собака. Он открыл окно.", ("门", "окно"))):
            with self.subTest(source=source):
                self.assertEqual(other_of_its_kind(source, translation), found)
        self.assertEqual(paragraph_doubts("火车开走了。", "Самолёт улетел."), ["В оригинале 火车, а в переводе «самолёт»."])

    def test_the_same_thing_in_other_words_is_not(self):
        for source, translation in (
                ("他把信递给她。", "Он протянул ей конверт."), ("他骑上马。", "Он вскочил на кобылу."), ("他胆小如鼠。", "Он труслив, как заяц."), ("对牛弹琴。", "Метать бисер перед свиньями."),
                ("灯灭了。", "Свет погас."), ("他推开门，走到窗前。", "Он вошёл и остановился у окна."), ("我们坐公交车回家。", "Мы вернулись домой на автобусе."),
                ("辰时，鸡叫了。", "В час дракона запели петухи."), ("他听见鸟叫，放下书。", "Он услышал птиц и отложил том."), ("孩子们在放风筝，狗在叫。", "Дети запускали воздушного змея под лай.")):
            with self.subTest(source=source):
                self.assertIsNone(other_of_its_kind(source, translation))
