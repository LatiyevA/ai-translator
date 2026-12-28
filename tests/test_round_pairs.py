"""Round 287: the finished book as a table of paragraphs, the original beside its translation."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import csv
import io
import json
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lxml import etree

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.formats import read_book
from ai_translator.pairs import read_pairs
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

    def test_a_translation_memory(self):
        memory = self.folder / "memory.tmx"
        self.run_cli(self.book, "--save-pairs", str(memory))
        root = etree.parse(memory).getroot()
        self.assertEqual((root.get("version"), root.find("header").get("srclang"), len(root.findall("body/tu"))), ("1.4", "zh-CN", 6))
        self.run_cli(self.book, "--save-pairs", str(self.table))
        self.assertEqual(read_pairs(memory), read_pairs(self.table))
        # A translation program sends it back with the texts in another order of languages, and with marks inside a segment.
        text = memory.read_text(encoding="utf-8").replace('xml:lang="zh-CN"', 'lang="ZH"').replace("Ли Мэй ушла.", 'Ли Мэй <bpt i="1"/>вышла.')
        memory.write_text(text, encoding="utf-8")
        output = self.run_cli(self.book, "--fix-file", str(memory))
        self.assertIn("Стало: Ли Мэй вышла.", output)
        self.assertIn("Ли Мэй вышла.", self.folder.joinpath("book.ru.txt").read_text(encoding="utf-8"))
        for content, message in (("<html/>", "не похож на TMX"), ("雪;Снег", "не похож на TMX"), ('<tmx><body><tu><tuv lang="en"><seg>x</seg></tuv></tu></body></tmx>', "нет пар")):
            memory.write_text(content, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, message):
                read_pairs(memory)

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
        self.assertIn("с расширением .xlsx, .csv или .tmx", self.run_cli(self.book, "--save-pairs", "table.ods", code=2))
        self.assertFalse((self.folder / "book.ru.txt").exists())

    def edited(self, delimiter=",", encoding="utf-8-sig", changes=()):
        """The table as a spreadsheet saves it after the reader's changes."""
        rows = [[*row, ""] for row in self.rows()]
        rows[0][3] = "Заметки"
        for number, text in changes:
            rows[number][2] = text
        path = self.folder / "edited.csv"
        with path.open("w", encoding=encoding, newline="") as file:
            csv.writer(file, delimiter=delimiter).writerows(rows)
        return path

    def test_the_edited_table_comes_back(self):
        self.run_cli(self.book, "--save-pairs", str(self.table))
        self.assertIn("нет изменённых абзацев", self.run_cli(self.book, "--fix-file", str(self.edited()), code=1))
        for delimiter, encoding, text in ((";", "utf-8-sig", "Ли Мэй вышла."), ("\t", "utf-16", "Ли Мэй исчезла."), (",", "utf-8", "'=Ли Мэй")):
            with self.subTest(encoding):
                output = self.run_cli(self.book, "--fix-file", str(self.edited(delimiter, encoding, [(3, text), (4, "")])))
                self.assertIn("Запросов к модели: 0.", output)
                written = (self.folder / "book.ru.txt").read_text(encoding="utf-8")
                self.assertIn(f"\n{text.lstrip(chr(39))}\n", written)
                self.assertIn("— Подожди, — сказал он. — Не уходи!", written)
        self.assertIn("«CSV UTF-8»", self.run_cli(self.book, "--fix-file", str(self.edited(";", "gb18030", [(3, "Нет")])), code=1))
        self.table.write_text("а,б\n1,2\n", encoding="utf-8")
        self.assertIn("нет столбцов", self.run_cli(self.book, "--fix-file", str(self.table), code=1))

    def test_equal_rows_and_strange_rows(self):
        with patch.dict(TEXTS, {"是。": "Да."}):
            self.book.write_text("是。\n是。\n下雨了。", encoding="utf-8")
            self.run_cli(self.book, "--save-pairs", str(self.table))
            self.run_cli(self.book, "--fix-file", str(self.edited(changes=[(2, "Угу.")])))
            result = self.folder / "book.ru.txt"
            self.assertEqual(result.read_text(encoding="utf-8").split("\n"), ["Да.", "Угу.", "Пошёл дождь."])
            # Without one of the equal rows nobody knows which of them the other is; the rest is taken.
            self.table.write_text("Перевод,Оригинал\nАга.,是。\nЛивень.,下雨了。\nСнег,雪\n", encoding="utf-8")
            output = self.run_cli(self.book, "--fix-file", str(self.table))
            self.assertIn("не нашлись в книге и пропущены: «是。»; «雪»", output)
            self.assertEqual(result.read_text(encoding="utf-8").split("\n"), ["Да.", "Угу.", "Ливень."])

    def test_a_workbook_holds_the_same_rows(self):
        path = self.folder / "table.xlsx"
        with patch.dict(TEXTS, {"下雨了。": "=1 <дождь> & «снег»"}):
            self.run_cli(self.book, "--save-pairs", str(self.table))
            self.run_cli(self.book, "--save-pairs", str(path))
        self.assertEqual(read_pairs(path), read_pairs(self.table))
        self.assertEqual(read_pairs(path)[-1], (SECOND, "下雨了。", "=1 <дождь> & «снег»"))
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                etree.fromstring(archive.read(name))
            sheet = archive.read("xl/worksheets/sheet1.xml").decode()
            self.assertIn(">=1 &lt;дождь&gt; &amp; «снег»</t>", sheet)
            # Text cells only, so nothing in a book can run as a formula.
            self.assertNotIn("<f>", sheet)
        self.assertIn("нет изменённых абзацев", self.run_cli(self.book, "--fix-file", str(path), code=1))

    def test_an_edited_workbook(self):
        from test_round_glossary_table import write_xlsx

        self.run_cli(self.book)
        cells = [("Глава", "Оригинал", "Перевод"), (SECOND, "下雨了。", "Полил дождь.")]
        path = self.folder / "table.xlsx"
        write_xlsx(path, "".join(f'<row r="{number}">' + "".join(f'<c t="inlineStr"><is><t>{cell}</t></is></c>' for cell in row) + "</row>"
                                 for number, row in enumerate(cells, 1)))
        self.assertIn("Стало: Полил дождь.", self.run_cli(self.book, "--fix-file", str(path)))
