"""Notes, advertisements and headings of a translator's own custom do not drown the real remarks on a translation."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.added_lines import added_lines
from ai_translator.alone import OwnCheck
from ai_translator.checking import Check
from ai_translator.formats import read_book
from ai_translator.ready import read_ready

STORY = [
    ("他答应保守秘密，第二天全村都知道了。", "Он обещал молчать, а назавтра об этом говорила вся деревня."), ("他买了三匹马。", "Он купил трёх лошадей."),
    ("河边有一座小庙。", "У реки стоял маленький храм."), ("雪下了一整夜。", "Снег шёл всю ночь."), ("他的女儿病了。", "Его дочь заболела."),
    ("她给父亲写了一封信。", "Она написала отцу письмо."), ("城门关了。", "Городские ворота закрылись."), ("老人喝了一碗茶。", "Старик выпил чашку чая."),
    ("他们在山上迷了路。", "В горах они заблудились."), ("狗在院子里叫。", "Во дворе лаяла собака."), ("船沉了。", "Корабль затонул."), ("他把刀放在桌上。", "Он положил нож на стол."),
]
CHAPTERS = len(STORY) // 2


class AddedLinesTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source, self.translation = Path(folder.name) / "a.txt", Path(folder.name) / "ru.txt"
        self.source.write_text("\n".join(line for number in range(CHAPTERS) for line in (f"第{number + 1}章 路", *(zh for zh, _ in STORY[2 * number:2 * number + 2]))), encoding="utf-8")

    def check(self, heading="Глава {}. Дорога", last=(), first=()):
        lines = [line for number in range(1, CHAPTERS + 1) for line in (*([heading.format(number)] if heading else []), *(line.format(number) for line in first),
                                                                        *(ru for _, ru in STORY[2 * number - 2:2 * number]), *(line.format(number) for line in last))]
        self.translation.write_text("\n".join(lines), encoding="utf-8")
        check = Check(self.source, self.translation)
        if heading:
            self.assertLessEqual(set(STORY), {(pair.source, pair.translation) for pair in check.pairs})
        return [(kind, reason) for _, kind, reason in check.found]

    def test_an_honest_note_is_no_mistake(self):
        for line in ("(Прим. пер.: ли — китайская мера длины, около полукилометра.)", "Примечание переводчика: лян — мера веса.", "[{}] Лян — мера веса, около 50 граммов.",
                     "От автора: сегодня две главы, голосуйте за книгу!", "[изображение]", "П.п.: игра слов."):
            with self.subTest(line):
                self.assertEqual(self.check(last=[line]), [])

    def test_one_line_in_every_chapter_is_told_once(self):
        for line, amount in (("Читайте на сайте snowbooks.example новые главы первыми!", 1), ("Конец главы {}.", 1), ("user123: спасибо, жду ещё", 1), ("{}.03.2024, 18:45", 1)):
            with self.subTest(line):
                found = self.check(last=[line])
                self.assertEqual([kind for kind, _ in found], ["site_lines"] * amount)
                self.assertIn(f"Таких строк {CHAPTERS}", found[0][1])

    def test_a_custom_of_the_translator(self):
        self.assertEqual(self.check("Часть {}. Дорога"), [("number_changed", "В оригинале 第1章, а в переводе «часть». Так названо мест: 6.")])
        self.assertLessEqual(len(self.check("")), 1)

    def test_roman_numerals(self):
        self.source.write_text("第18章 路\n他走了。", encoding="utf-8")
        self.translation.write_text("Глава XVIII. Дорога\nОн ушёл.", encoding="utf-8")
        self.assertEqual(Check(self.source, self.translation).found, [])

    def test_a_refrain_of_the_story_stays(self):
        self.assertEqual(added_lines(["雪还在下，谁也不说话。"] * 6, ["Снег всё шёл, и все молчали."] * 6 + ["Он ушёл."] * 20), {})
        self.assertEqual(added_lines(["他说好。"] * 9, ["— Хорошо, я согласен."] * 9), {})
        # The words of the author stand in the original too.
        self.assertEqual(added_lines(["作者有话说：今天两更。"], ["От автора: сегодня две главы."]), {})

    def test_the_translation_alone(self):
        self.check(last=["Конец главы."])
        self.assertEqual([kind for _, kind, _ in OwnCheck(self.translation).found], ["site_lines"])

    def test_the_notes_are_not_taken_for_the_text(self):
        self.check(last=["(Прим. пер.: ли — китайская мера длины, около полукилометра.)"])
        units = [unit for section in read_book(self.source).sections for unit in section]
        self.assertFalse([text for text in read_ready(self.translation, self.source, units, None, {}).texts.values() if "Прим" in text])
