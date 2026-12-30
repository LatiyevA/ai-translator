"""A verb before its subject, sayings that want a «не», a word whose denial is lost, and an «я» that became «он»."""

import unittest

from ai_translator.gender import pronoun_doubt
from ai_translator.grammar import disagreement
from ai_translator.pipeline import paragraph_doubts


class WhoActsAndDeniesTests(unittest.TestCase):
    def test_a_verb_before_its_subject(self):
        for text in ("Писал она как курица лапой.", "Шла он медленно, прихрамывая.", "Уложив ребёнка, он села поесть.", "В лесу стоял неправдоподобная тишина.", "Вдруг раздалась стук в дверь.", "Во дворе залаял собаки.", "Ветер вывернула его зонт."):
            with self.subTest(text=text):
                self.assertIsNotNone(disagreement(text))

    def test_sayings_that_want_a_denial(self):
        for text in ("Яд этот имеет ни цвета, ни запаха.", "В небе было ни облачка.", "А он и бровью повёл.", "Когда он примчался, отца уже стало.", "Он три года капли в рот брал."):
            with self.subTest(text=text):
                self.assertIsNotNone(disagreement(text))

    def test_right_russian_passes(self):
        for text in (
            "Он не обратил внимания.", "Он и глазом не моргнул.", "Он не был ни трусом, ни героем.", "Самолёт задержали.", "Собрание отложили.", "Суп съела, посуду помыла.", "И правда пошёл дождь.", "Вчера он проспал ночь и день.",
            "От тайной книги мало что осталось.", "Она на шестом месяце.", "Между семью холмами.", "Он встал в пять утром.", "Она приехала в дорогой машине.", "Меч держала она.", "Что сказала она вчера?", "Пробежала кошка.", "Рядом стояли дом и сарай.", "Угол она подмела.", "Врач опоздала на час.",
        ):
            with self.subTest(text=text):
                self.assertIsNone(disagreement(text))

    def test_a_denied_word_that_is_stated(self):
        for source, translation in (("他没有离开。", "Он ушёл."), ("他没有睡。", "Он заснул."), ("她没有进去。", "Она вошла.")):
            with self.subTest(source=source):
                self.assertTrue(paragraph_doubts(source, translation))
        for source, translation in (("他没有离开。", "Он не ушёл."), ("他从不迟到，今天却晚了半个小时。", "Он всегда приходил вовремя, а сегодня опоздал на полчаса."), ("他宁可辞职也不道歉。", "Он лучше уволится, чем извинится.")):
            with self.subTest(source=source):
                self.assertEqual(paragraph_doubts(source, translation), [])

    def test_an_i_that_became_he(self):
        self.assertIsNotNone(pronoun_doubt("十八岁那年，我第一次离开家。", "Мне было восемнадцать, когда он впервые уехал из дома."))
        self.assertIsNone(pronoun_doubt("十八岁那年，我第一次离开家。", "Мне было восемнадцать, когда я впервые уехал из дома."))
        self.assertIsNone(pronoun_doubt("我的剑断了。", "Меч сломался, и он больше не послужит мне."))

    def test_thousands_in_one_word(self):
        for source, translation in (("三十万大军。", "Трёхсоттысячная армия."), ("二十五万人。", "Двухсотпятидесятитысячная толпа."), ("五百万人口的城市。", "Пятимиллионный город."), ("三千大军。", "Трёхтысячная армия.")):
            with self.subTest(source=source):
                self.assertEqual(paragraph_doubts(source, translation), [])
        self.assertTrue(paragraph_doubts("三十万大军。", "Двухсоттысячная армия."))

    def test_free_translations_pass(self):
        for source, translation in (
            ("“轰隆”一声巨响，半边山崖塌了下来，把来路堵得严严实实。", "Раздался страшный грохот. Половина утёса обрушилась и наглухо завалила дорогу, по которой они пришли."),
            ("大船在风浪里颠簸了一夜，天亮时，桅杆断了一根，好在人都没事。", "Всю ночь большой корабль швыряло на волнах. К рассвету одной мачты как не бывало, но люди, к счастью, уцелели."),
            ("飞船进入轨道后，舷窗外的地球像一颗蓝色的玻璃珠。", "Корабль вышел на орбиту. Земля за иллюминатором напоминала голубой стеклянный шарик."),
            ("她习惯睡前喝一杯热牛奶，这个习惯保持了二十年。", "Перед сном она всегда выпивала стакан тёплого молока и за двадцать лет ни разу не изменила этой привычке."),
            ("老夫人年纪大了，却偏偏爱打听。", "Старая госпожа была в летах, а расспрашивать она всё равно любила."),
            ("“你欠我的，打算什么时候还？”她抱着胳膊倚在门框上，似笑非笑。", "— И когда же ты собираешься вернуть мне должок? — Скрестив руки на груди, она прислонилась к косяку, и на губах её играла полуулыбка."),
        ):
            with self.subTest(source=source):
                self.assertEqual(paragraph_doubts(source, translation), [])


if __name__ == "__main__":
    unittest.main()
