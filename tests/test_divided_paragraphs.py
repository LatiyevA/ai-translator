"""A translator divides a long paragraph into three or makes one of three short ones: each part still finds its original."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.checking import Check, Paragraph, pair_up
from ai_translator.formats import read_book
from ai_translator.ready import read_ready

STORY = [
    ("他答应保守秘密，第二天全村都知道了。", "Он обещал молчать, а назавтра об этом говорила вся деревня."), ("他买了三匹马。", "Он купил трёх лошадей."),
    ("河边有一座小庙。", "У реки стоял маленький храм."), ("雪下了一整夜。", "Снег шёл всю ночь."), ("他的女儿病了。", "Его дочь заболела."),
    ("她给父亲写了一封信。", "Она написала отцу письмо."), ("城门关了。", "Городские ворота закрылись."), ("老人喝了一碗茶。", "Старик выпил чашку чая."),
    ("他们在山上迷了路。", "В горах они заблудились."), ("狗在院子里叫。", "Во дворе лаяла собака."), ("船沉了。", "Корабль затонул."), ("他把刀放在桌上。", "Он положил нож на стол."),
]


def book(groups, side):
    return ["".join((" " if side and place else "") + STORY[number][side] for place, number in enumerate(group)) for group in groups]


WHOLE = [[0], [1, 2, 3], [4], [5], [6], [7], [8], [9], [10, 11]]
# Three of one, then one of three.
DIVIDED = [[0], [1], [2], [3], [4], [5], [6, 7, 8], [9], [10, 11]]


class DividedTests(TestCase):
    def test_every_sentence_finds_its_own(self):
        for ours, theirs in ((WHOLE, DIVIDED), (DIVIDED, WHOLE)):
            with self.subTest(ours=ours):
                pairs = pair_up([Paragraph(text) for text in book(ours, 0)], [Paragraph(text) for text in book(theirs, 1)])
                for source, translation in STORY:
                    self.assertTrue(any(source in pair.source and translation in pair.translation for pair in pairs), source)

    def test_nothing_is_told_and_all_is_taken(self):
        with TemporaryDirectory() as folder:
            source, translation = Path(folder) / "a.txt", Path(folder) / "ru.txt"
            source.write_text("\n".join(book(DIVIDED, 0)), encoding="utf-8")
            translation.write_text("\n".join(book(WHOLE, 1)), encoding="utf-8")
            self.assertEqual(Check(source, translation).found, [])
            units = [unit for section in read_book(source).sections for unit in section]
            taken = read_ready(translation, source, units, None, {}).texts
            self.assertEqual([taken.get(place) for place in (1, 2, 3)], [STORY[number][1] for number in (1, 2, 3)])
