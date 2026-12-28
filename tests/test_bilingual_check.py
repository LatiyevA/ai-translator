"""A book in two languages is checked by its own original, in whatever way the two stand side by side."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import csv
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.alone import OwnCheck
from ai_translator.checking import Check, bilingual, read_original, read_translation
from ai_translator.cli import main
from ai_translator.ebook import Original, writer
from ai_translator.pagination import without_pages
from ai_translator.pairs import read_pairs, write_pairs
from ai_translator.uniting import read_novel

PAIRS = [
    ("第1章 路", "Глава 1. Дорога"),
    ("他答应保守秘密，第二天全村都知道了。", "Он обещал молчать, а назавтра об этом говорила вся деревня."),
    ("她买了一匹马。", "Она продала лошадь."),
    ("他走出房间。", "Он вышел из комнаты."),
    ("第2章 雪", "Глава 2. Снег"),
    ("三天前他走了。", "Он уехал три дня назад."),
    ("下雪了。", "Пошёл снег."),
    ("从东走到西", "С востока на запад"),
]
RUSSIAN = [russian for _, russian in PAIRS]


class BilingualTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def written(self, name, text):
        path = self.folder / name
        path.write_text(text, encoding="utf-8")
        return path

    def told(self, path):
        check = OwnCheck(path)
        self.assertIn("сверен с оригиналом из самой книги", check.amounts())
        self.assertEqual([pair.translation for pair, _, _ in check.found], ["Она продала лошадь."])
        self.assertEqual([item.text for item in read_translation(path)], RUSSIAN)
        self.assertEqual([item.text for item in read_original(path)], [chinese for chinese, _ in PAIRS])

    def test_paragraphs_by_turns(self):
        self.told(self.written("a.txt", "\n".join(f"{chinese}\n{russian}" for chinese, russian in PAIRS)))

    def test_two_columns(self):
        for name, line in (("tab", "{0}\t{1}"), ("spaces", "{0}  {1}"), ("russian first", "{1}\t{0}")):
            with self.subTest(name):
                self.told(self.written(f"{name}.txt", "\n".join(line.format(*pair) for pair in PAIRS)))

    def test_a_table_of_a_page(self):
        self.told(self.written("a.md", "\n".join(f"| {chinese} | {russian} |" for chinese, russian in PAIRS)))
        rows = "".join(f"<tr><td>{chinese}</td><td>{russian}</td></tr>" for chinese, russian in PAIRS)
        self.told(self.written("a.html", f"<html><body><table>{rows}</table></body></html>"))

    def test_a_table_of_pairs(self):
        for kind in (".csv", ".xlsx", ".tmx"):
            with self.subTest(kind):
                write_pairs(path := self.folder / f"pairs{kind}", (("", *pair) for pair in PAIRS), kind)
                self.told(path)

    def test_a_table_without_a_heading(self):
        for order in (1, -1):
            path = self.folder / f"bare{order}.csv"
            with path.open("w", encoding="utf-8", newline="") as file:
                csv.writer(file).writerows([number, *pair[::order]] for number, pair in enumerate(PAIRS))
            with self.subTest(order):
                self.assertEqual(read_pairs(path), [("", *pair) for pair in PAIRS])
                self.told(path)

    def test_a_table_of_something_else(self):
        path = self.written("a.csv", "张三,Zhang San\n李四,Li Si\n")
        with self.assertRaisesRegex(ValueError, "нет столбцов"):
            read_pairs(path)

    def test_one_name_in_the_contents(self):
        path = self.written("a.txt", "\n".join(f"{chinese}\n{russian}" for chinese, russian in PAIRS))
        novel = read_novel(path, datetime(2026, 1, 1, tzinfo=timezone.utc))
        self.assertEqual([section.title for section in novel.sections], ["Глава 1. Дорога", "Глава 2. Снег"])
        self.assertEqual(novel.sections[0].paragraphs[0], "第1章 路")
        self.assertIsInstance(novel.sections[0].paragraphs[0], Original)
        for kind in (".epub", ".fb2"):
            with self.subTest(kind):
                writer(target := self.folder / f"a{kind}", lambda _: novel)(target)
                self.told(target)

    def test_two_chapters_of_one_language_stay(self):
        path = self.written("a.txt", "Глава 1. Дорога\nГлава 1. Снег\nПошёл снег.\nГлава 2. Дождь\nПошёл дождь.\n")
        novel = read_novel(path, datetime(2026, 1, 1, tzinfo=timezone.utc))
        self.assertEqual([section.title for section in novel.sections], ["Глава 1. Дорога", "Глава 1. Снег", "Глава 2. Дождь"])

    def test_a_bilingual_book_as_the_original(self):
        both = self.written("a.txt", "\n".join(f"{chinese}\n{russian}" for chinese, russian in PAIRS))
        russian = self.written("ru.txt", "\n".join(RUSSIAN))
        check = Check(both, russian)
        self.assertEqual((check.paragraphs, check.translated, len(check.found)), (len(PAIRS), len(PAIRS), 1))

    def test_the_names_and_pairs_of_one_file(self):
        path = self.written("a.txt", "\n".join(f"{chinese}\n{russian}" for chinese, russian in PAIRS))
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(main(["check", str(path), "--save-pairs", str(table := self.folder / "pairs.csv")]), 0)
        self.assertEqual([pair[1:] for pair in read_pairs(table)], PAIRS)

    def test_a_translation_with_a_few_words_in_chinese(self):
        path = self.written("a.txt", "\n".join([*RUSSIAN * 3, "道", "На стене висел свиток: 道."]))
        self.assertFalse(bilingual(path))
        self.assertIn("оригинала нет", OwnCheck(path).amounts())

    def test_a_line_without_an_end(self):
        both = self.written("a.txt", "他很喜欢这个地方，每天都来\nОн очень любил это место и приходил сюда каждый день, даже зимой\n他走了。\nОн ушёл.\n")
        self.assertEqual(OwnCheck(both).found, [])
        alone = self.written("ru.txt", "Он очень любил это место и приходил сюда каждый день, даже зимой\nОн ушёл.\n")
        self.assertEqual(len(OwnCheck(alone).found), 1)


class PagesTests(TestCase):
    def test_the_numbers_of_russian_pages(self):
        lines = [f"{place} раз он прошёл мимо дома" if place % 2 else f"и {place} раз вернулся." for place in range(40)]
        for number in ("- {} -", "{}"):
            with self.subTest(number):
                paged = [text for place, line in enumerate(lines) for text in ((line, number.format(place // 5 + 1)) if place % 5 == 4 else (line,))]
                self.assertEqual(without_pages(paged), lines)

    def test_numbers_that_do_not_count_stay(self):
        lines = ["Он назвал число.", "22", "Она покачала головой.", "5", "Все молчали."]
        self.assertEqual(without_pages(lines), lines)
