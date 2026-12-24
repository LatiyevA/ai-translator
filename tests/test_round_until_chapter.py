"""translate --until-chapter takes the first chapters of a long book; the rest comes later without paying twice."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import csv
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.formats import read_book
from ai_translator.provider import Usage

NAMES = {"一": "первая", "二": "вторая", "三": "третья"}


class Backend:
    def __init__(self):
        self.usage = Usage()
        self.asked: list[str] = []

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        blocks = json.loads(data)["blocks"]
        self.asked.append("".join(block["text"] for block in blocks))
        return {"translations": [{"id": block["id"], "text": f"Глава {NAMES[block['text'][1]]}" if block["text"].startswith("第")
                                  else f"Строка {NAMES[block['text'][-2]]}."} for block in blocks]}


class UntilChapterTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.book = self.directory / "book.txt"
        self.book.write_text("".join(f"第{name}章\n\n雨{name}。\n雪{name}。\n\n" for name in NAMES), encoding="utf-8")
        self.backend = Backend()

    def run_cli(self, *arguments, command="translate", book=None):
        output = io.StringIO()
        self.backend.asked.clear()
        with patch.object(pipeline, "provider_backend", lambda *_: self.backend), redirect_stdout(output), redirect_stderr(output):
            status = cli([command, "--no-auto-glossary", *map(str, arguments), str(book or self.book)]) or 0
        return status, output.getvalue()

    def read(self, name):
        return (self.directory / name).read_text(encoding="utf-8")

    def test_the_first_chapters_and_then_the_whole_book(self):
        status, text = self.run_cli("--until-chapter", 2, "--save-pairs", self.directory / "pairs.csv")
        self.assertEqual(status, 0, text)
        self.assertIn("Берутся первые главы, 2 из 3. Последняя: 第二章.", text)
        # One batch holds the whole of this book, and what lies beyond the choice is cut off it.
        self.assertEqual(self.backend.asked, ["第一章雨一。雪一。第二章雨二。雪二。"])
        self.assertEqual(self.read("book.1-2.ru.txt"), "Глава первая\n\nСтрока первая.\nСтрока первая.\n\nГлава вторая\n\nСтрока вторая.\nСтрока вторая.\n\n")
        with (self.directory / "pairs.csv").open(encoding="utf-8-sig", newline="") as table:
            self.assertEqual(len(list(csv.reader(table))), 7)
        status, text = self.run_cli("--until-chapter", 2, command="inspect")
        self.assertIn("Кеш покрывает весь выбранный запуск", text)
        self.assertIn("Блоков с китайским текстом: 6. Иероглифов: 14.", text.replace("иероглифов", "Иероглифов"))
        self.assertEqual(self.run_cli()[0], 0)
        self.assertEqual(self.read("book.ru.txt").count("Глава"), 3)
        # A fix works on the chosen chapters too, and reaches the whole book.
        status, text = self.run_cli("--until-chapter", 2, "--force", "--fix", "第二章", "--fix-text", "Глава 2. Дождь")
        self.assertEqual((status, self.backend.asked), (0, []), text)
        self.assertIn("Глава 2. Дождь", self.read("book.1-2.ru.txt"))

    def test_chapters_that_run_at_once_are_never_asked_twice(self):
        for amount, asked in ((1, ["第一章雨一。雪一。"]), (2, ["第二章雨二。雪二。"]), (3, ["第三章雨三。雪三。"])):
            status, text = self.run_cli("--parallel", 2, "--until-chapter", amount)
            self.assertEqual((status, self.backend.asked), (0, asked), text)
        self.assertEqual(self.run_cli("--parallel", 2)[0], 0)
        self.assertEqual(self.backend.asked, [])
        self.assertEqual(self.read("book.1-3.ru.txt"), self.read("book.ru.txt"))
        self.assertTrue(self.read("book.ru.txt").startswith(self.read("book.1-2.ru.txt")))

    def test_other_formats(self):
        status, text = self.run_cli("--until-chapter", 1, "-o", self.directory / "part.epub")
        self.assertEqual(status, 0, text)
        self.assertEqual([chapter.title for chapter in read_book(self.directory / "part.epub", with_chapters=True).chapters], [])
        source = self.directory / "zh.epub"
        read_book(self.book, with_chapters=True).writer(source, self.book)(source)
        status, text = self.run_cli("--until-chapter", 1, book=source)
        self.assertEqual(status, 0, text)
        self.assertNotIn("雨二", "".join(self.backend.asked))
        left = [unit.source for section in read_book(self.directory / "zh.1.ru.epub").sections for unit in section]
        self.assertIn("雨二。", left)
        self.assertNotIn("雨一。", left)
        # The contents name the chapters that are not translated as they were.
        self.assertIn("第三章", left)

    def test_wrong_choices(self):
        self.assertIn("Глав с китайским текстом: 3", self.run_cli("--until-chapter", 4)[1])
        self.assertIn("нельзя сочетать с пробой", self.run_cli("--until-chapter", 1, "--for", "sample", command="inspect")[1])
        self.book.write_text("雨一。\n", encoding="utf-8")
        self.assertIn("границы глав в книге не найдены", self.run_cli("--until-chapter", 1)[1])
