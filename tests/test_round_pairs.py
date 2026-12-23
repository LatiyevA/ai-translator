"""Round 287: the finished book as a table of paragraphs, the original beside its translation."""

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

BOOK = "序\n第一章 雪\n李梅走了。\n“等等，”他说，\"别走！\"\n第二章 雨\n下雨了。"
TEXTS = {"序": "Пролог", "第一章 雪": "Глава 1. Снег", "李梅走了。": "Ли Мэй ушла.", "“等等，”他说，\"别走！\"": "— Подожди, — сказал он. — Не уходи!",
         "第二章 雨": "Глава 2. Дождь", "下雨了。": "Пошёл дождь."}
HEADING, FIRST, SECOND = "Глава 1. Снег", "Пролог · Глава 1. Снег", "Глава 2. Дождь"


class Backend:
    usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        return {"translations": [{"id": block["id"], "text": TEXTS[block["text"]]} for block in json.loads(data)["blocks"]]}


class PairTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.book, self.table = self.folder / "book.txt", self.folder / "table.csv"
        self.book.write_text(BOOK, encoding="utf-8")

    def run_cli(self, book, *arguments, code=0):
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", str(book), "--no-auto-glossary", "--force", *arguments]) or 0, code, output.getvalue())
        return output.getvalue()

    def rows(self):
        with self.table.open(encoding="utf-8-sig", newline="") as file:
            return list(csv.reader(file))

    def test_every_paragraph_has_a_row(self):
        wanted = [["Глава", "Оригинал", "Перевод"], [FIRST, "序", "Пролог"], [FIRST, "第一章 雪", HEADING], [FIRST, "李梅走了。", "Ли Мэй ушла."],
                  [FIRST, "“等等，”他说，\"别走！\"", "— Подожди, — сказал он. — Не уходи!"], [SECOND, "第二章 雨", SECOND], [SECOND, "下雨了。", "Пошёл дождь."]]
        self.run_cli(self.book)
        # The table of a book that is ready takes the answers of its cache.
        output = self.run_cli(self.book, "--save-pairs", str(self.table))
        self.assertIn("Запросов к модели: 0.", output)
        self.assertIn("table.csv", output)
        self.assertEqual(self.rows(), wanted)
        self.table.unlink()
        self.run_cli(self.book, "--partial", "--save-pairs", str(self.table))
        self.assertEqual(self.rows(), wanted)
        self.run_cli(self.book, "--save-pairs", str(self.table), "--fix", "Пошёл дождь", "--fix-text", "=1+1")
        self.assertEqual(self.rows()[-1], [SECOND, "下雨了。", "'=1+1"])

    def test_a_table_of_contents_is_left_out(self):
        epub = self.folder / "book.epub"
        read_book(self.book, with_chapters=True).writer(epub, self.book)(epub)
        self.run_cli(epub, "--save-pairs", str(self.table), "--bilingual")
        rows = self.rows()[1:]
        self.assertEqual([row[2] for row in rows if row[1] == "第二章 雨"], [SECOND])
        self.assertIn([HEADING, "李梅走了。", "Ли Мэй ушла."], rows)

    def test_wrong_paths(self):
        self.assertIn("с расширением .csv", self.run_cli(self.book, "--save-pairs", "table.xlsx", code=2))
        self.assertFalse((self.folder / "book.ru.txt").exists())
