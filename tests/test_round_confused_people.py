"""The people of a book who are confused in its translation."""

from unittest import TestCase

from ai_translator.checking import Pair, look_over
from ai_translator.people import People

NAMES = {"李明": "Ли Мин", "王强": "Ван Цян", "苏小婉": "Су Сяовань", "赵云飞": "Чжао Юньфэй", "李青云": "Ли Цинъюнь"}


class PeopleTests(TestCase):
    def test_another_person_or_another_order_is_told(self):
        people = People(NAMES)
        for source, translation in (
                ("李明杀了王强。", "Ван Цян убил Ли Мина."),
                ("苏小婉走进房间，看见李明坐在窗前。", "Ли Мин вошёл в комнату и увидел, что Су Сяовань сидит у окна."),
                ("李明拦住了赵云飞。", "Чжао Юньфэй преградил путь Ли Мину."),
                ("“你来了。”王强说。", "— Ты пришёл, — сказал Ли Мин."),
                ("李青云没有说话。", "Ван Цян промолчал."),
                ("王强把信交给苏小婉。", "Су Сяовань отдала письмо Ван Цяну."),
                ("天黑了。王强骂了李明一顿。", "Стемнело. Ли Мин отругал Ван Цяна."),
        ):
            with self.subTest(source=source):
                self.assertIsNotNone(people.confused(source, translation))
        self.assertEqual(people.confused("王强笑了。", "Ли Мин засмеялся."), "В оригинале 王强 («Ван Цян»), а в переводе «Ли Мин».")

    def test_a_free_translation_is_not(self):
        people = People(NAMES)
        for source, translation in (
                ("李明被王强打了一拳。", "Ван Цян ударил Ли Мина кулаком."),
                ("李明身后，王强拔出了剑。", "Ван Цян за спиной Ли Мина обнажил меч."),
                ("李明和王强下山了。", "Ван Цян и Ли Мин спустились с горы."),
                ("李明看着他。", "Ван Цян поймал взгляд Ли Мина."),
                ("小婉笑了。", "Су Сяовань улыбнулась."),
                ("李明走了。", "Мин ушёл."),
                ("李明的剑刺中了王强。", "Ван Цян был ранен мечом Ли Мина."),
                ("“李明，”王强说，“走吧。”", "— Ван Цян, — позвал Ли Мин."),
                ("李明对王强说：“走吧。”", "— Пойдём, — сказал Ли Мин Ван Цяну."),
                ("李明走进来，王强站了起来。", "Когда вошёл Ли Мин, Ван Цян встал."),
                ("李公子笑了。", "Ли Цинъюнь улыбнулся."),
                ("李明走了进来。", "Вошёл господин Ли."),
                ("李明在王强对面坐下。", "Напротив Ван Цяна сел Ли Мин."),
                ("李明听王强说完，站了起来。", "Ван Цян договорил, и Ли Мин встал."),
                ("李明杀了王强。", "Ли Мин убил Ван Цяна."),
                ("王强是李明的弟弟。", "Ван Цян — младший брат Ли Мина."),
                ("李明的弟弟是王强。", "Ван Цян — младший брат Ли Мина."),
                ("除了李明，王强也来了。", "Кроме Ли Мина пришёл и Ван Цян."),
                ("李青云来了。", "Пришёл Цинъюнь."),
        ):
            with self.subTest(source=source):
                self.assertIsNone(people.confused(source, translation))

    def test_check_learns_the_people_from_the_book(self):
        lines = [("李明走进房间，王强坐在窗前。", "Ли Мин вошёл в комнату, у окна сидел Ван Цян."), ("“你来了。”王强说。", "— Ты пришёл, — сказал Ван Цян."), ("李明没有回答。", "Но Ли Мин не ответил."),
                 ("山上，王强拔出了剑。", "На горе Ван Цян обнажил меч."), ("雪地里，李明倒下了。", "На снег упал Ли Мин.")] * 2 + [("王强下山了。", "Ли Мин спустился с горы.")]
        rows = look_over([Pair(source, text, "", place) for place, (source, text) in enumerate(lines, 1)], {}, {})
        self.assertIn((11, "name_unexpected", "В оригинале 王强 («Ван Цян»), а в переводе «Ли Мин»."), [(pair.place, kind, reason) for pair, kind, reason in rows])
        self.assertEqual({pair.place for pair, kind, _ in rows if kind == "name_unexpected"}, {11})
