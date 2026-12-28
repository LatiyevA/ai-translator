"""Chapters that stand in a ready translation in another order than in its original."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.chapter_order import as_translated
from ai_translator.checking import Check, other_translation
from ai_translator.formats import read_book
from ai_translator.ready import read_ready

STORY = [
    ("他答应保守秘密，第二天全村都知道了。", "Он обещал молчать, а назавтра об этом говорила вся деревня."), ("他买了三匹马。", "Он купил трёх лошадей."),
    ("河边有一座小庙。", "У реки стоял маленький храм."), ("雪下了一整夜。", "Снег шёл всю ночь."), ("他的女儿病了。", "Его дочь заболела."),
    ("她给父亲写了一封信。", "Она написала отцу письмо."), ("城门关了。", "Городские ворота закрылись."), ("老人喝了一碗茶。", "Старик выпил чашку чая."),
    ("他们在山上迷了路。", "В горах они заблудились."), ("狗在院子里叫。", "Во дворе лаяла собака."), ("船沉了。", "Корабль затонул."), ("他把刀放在桌上。", "Он положил нож на стол."),
]


class OrderTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source, self.translation = Path(folder.name) / "a.txt", Path(folder.name) / "ru.txt"
        self.source.write_text(self.book(range(1, 7), 0), encoding="utf-8")

    @staticmethod
    def book(chapters, side):
        heading = "第{}章 路", "Глава {}. Дорога"
        return "\n".join(line for number in chapters for line in (heading[side].format(number), *(pair[side] for pair in STORY[2 * number - 2:2 * number])))

    def test_a_chapter_in_another_place(self):
        self.translation.write_text(self.book((1, 2, 5, 3, 4, 6), 1), encoding="utf-8")
        check = Check(self.source, self.translation)
        self.assertEqual([(kind, reason) for _, kind, reason in check.found],
                         [("chapters", "В переводе глава 5 стоит после главы 2, а в оригинале после главы 4.")])
        self.assertEqual({(pair.source, pair.translation) for pair in check.pairs} & set(STORY), set(STORY))
        self.assertEqual(check.found[0][0].translation, "Глава 5. Дорога")

    def test_the_first_chapter_in_another_place(self):
        self.translation.write_text(self.book((2, 3, 1, 4, 5, 6), 1), encoding="utf-8")
        self.assertEqual([reason for _, _, reason in Check(self.source, self.translation).found], ["В переводе глава 1 стоит после главы 3, а в оригинале первой."])

    def test_the_ready_translation_is_taken_whole(self):
        self.translation.write_text(self.book((1, 2, 5, 3, 4, 6), 1), encoding="utf-8")
        ready = read_ready(self.translation, self.source, [unit for section in read_book(self.source).sections for unit in section], None, {})
        self.assertEqual(set(ready.texts.values()) & {russian for _, russian in STORY}, {russian for _, russian in STORY})
        others = other_translation(self.translation, self.source.read_text(encoding="utf-8").splitlines())
        self.assertEqual({(source, text) for _, source, text in others} & set(STORY), set(STORY))

    def test_the_same_order(self):
        self.assertIsNone(as_translated([None, 1, None, 2, 3], [1, None, 3]))
        # Two volumes that count from the beginning, and an order that means nothing.
        self.assertIsNone(as_translated([1, 2, 1, 2], [2, 1, 1, 2]))
        self.assertIsNone(as_translated([1, 2, 3, 4], [4, 3, 2, 1]))
