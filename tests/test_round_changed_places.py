"""Who saved whom: people by their trades, and characters by the names of the glossary."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main as cli
from ai_translator.pipeline import paragraph_doubts
from ai_translator.roles import names_changed_roles

NAMES = {"张伟": "Чжан Вэй", "李刚": "Ли Ган", "李梅": "Ли Мэй", "赫敏": "Гермиона", "徐峰": "Сюй Фэн"}


class ChangedPlacesTests(TestCase):
    def test_people_by_their_trades(self):
        for source, translation in (("警察抓住了小偷。", "Вор поймал полицейского."), ("猎人打死了狼。", "Волк убил охотника."), ("老师批评了学生。", "Ученик отругал учителя."),
                                    ("刺客杀了皇帝。", "Император убил убийцу."), ("奶奶责备孩子。", "Ребёнок упрекал бабушку.")):
            with self.subTest(source):
                self.assertTrue(any("всё наоборот" in doubt for doubt in paragraph_doubts(source, translation)))
        for source, translation in (("警察抓住了小偷。", "Полицейский поймал вора."), ("猎人打死了狼。", "Волка убил охотник."), ("奶奶责备孩子。", "Бабушка бранила ребёнка."), ("强盗抢了商人。", "Купца ограбили разбойники.")):
            with self.subTest(source):
                self.assertEqual([], paragraph_doubts(source, translation))

    def test_characters_by_their_names(self):
        for source, translation, actor in (
            ("张伟救了李刚。", "Ли Ган спас Чжан Вэя.", "Ли Ган"), ("張偉救了李剛。", "Ли Ган спас Чжан Вэя.", "Ли Ган"), ("张伟救了李梅。", "Ли Мэй спасла Чжан Вэя.", "Ли Мэй"),
            ("李刚被张伟打败了。", "Ли Ган победил Чжан Вэя.", "Ли Ган"), ("赫敏看着徐峰。", "Сюй Фэн долго смотрел на Гермиону.", "Сюй Фэн"), ("张伟问李刚去哪儿。", "Ли Ган спросил Чжан Вэя, куда идти.", "Ли Ган"),
            ("张伟救了李刚。", "Чжан Вэй спас Ли Гана.", None), ("张伟救了李刚。", "Ли Гана спас Чжан Вэй.", None), ("张伟救了李刚。", "Ли Ган был спасён Чжан Вэем.", None), ("李刚被张伟打败了。", "Ли Ган проиграл Чжан Вэю.", None),
            ("赫敏看着徐峰。", "Гермиона смотрела на Сюй Фэна.", None), ("张伟和李刚打了徐峰。", "Чжан Вэй и Ли Ган избили Сюй Фэна.", None), ("张伟等李刚回来。", "Ли Ган заставил Чжан Вэя ждать.", None),
        ):
            with self.subTest(source, translation=translation):
                self.assertEqual(actor, (names_changed_roles(source, translation, NAMES) or (None, None))[1])
        self.assertEqual(("张伟救了李刚", "Ли Ган"), names_changed_roles("張偉救了李剛。", "Ли Ган спас Чжан Вэя.", {"張偉": "Чжан Вэй", "李剛": "Ли Ган"}))

    def test_the_check_of_a_book_tells_it(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        for name, text in (("a.txt", "第一章 雪\n张伟救了李刚。\n雪停了。\n"), ("b.txt", "Глава 1. Снег\nЛи Ган спас Чжан Вэя.\nСнег перестал.\n"), ("n.json", json.dumps(NAMES))):
            (folder / name).write_text(text, encoding="utf-8")
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertFalse(cli(["check", str(folder / "a.txt"), str(folder / "b.txt"), "--glossary", str(folder / "n.json")]))
        self.assertIn("В оригинале 张伟救了李刚, а в переводе всё наоборот: действует «Ли Ган».", output.getvalue())
