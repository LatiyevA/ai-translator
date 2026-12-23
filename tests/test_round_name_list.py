"""Round 222: a list of names and terms at the end of the finished book."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.formats import read_book
from ai_translator.name_list import name_lines
from ai_translator.provider import Usage

BOOK = "第一章 雪\n李梅走了。\n李梅笑了。\n第二章 雨\n内力很强，内力。"
TEXTS = {"第一章 雪": "Глава 1. Снег", "李梅走了。": "Ли Мэй ушла.", "李梅笑了。": "Ли Мэй улыбнулась.", "第二章 雨": "Глава 2. Дождь",
         "内力很强，内力。": "Внутренняя сила велика, сила."}
GLOSSARY = {"李梅": {"ru": "Ли Мэй", "strict": False, "note": "девушка."}, "内力": "внутренняя сила", "张伟": "Чжан Вэй"}
LIST = ["Имена и термины", "Ли Мэй (李梅) — девушка"]


class Backend:
    usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        return {"translations": [{"id": block["id"], "text": TEXTS[block["text"]]} for block in json.loads(data)["blocks"]]}


class NameListTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.glossary = self.folder / "names.json"
        self.glossary.write_text(json.dumps(GLOSSARY, ensure_ascii=False), encoding="utf-8")

    def run_cli(self, book, *arguments):
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", str(book), "--no-auto-glossary", "--glossary", str(self.glossary), "--name-list", "--force",
                                  *arguments]) or 0, 0, output.getvalue())
        return output.getvalue()

    def test_the_lines(self):
        glossary = {"张伟": "Чжан Вэй", "李梅": {"ru": "Ли Мэй", "aliases": ["小梅"], "note": "девушка,\nговорит язвительно."}, "剑": "меч",
                    "内力": {"ru": "внутренняя сила", "note": "энергия бойца"}, "王强": "Ван Цян", "张二": "Ёжик", "张三": "Ёжик"}
        self.assertEqual(name_lines(glossary, ["张伟和李梅", "小梅的剑和剑", "张伟，内力，内力，王强", "张二张二张三张三"]), [
            "внутренняя сила (内力) — энергия бойца", "Ёжик (张二, 张三)", "Ли Мэй (李梅) — девушка, говорит язвительно", "Чжан Вэй (张伟)"])

    def test_measures_and_things_are_explained(self):
        written = [("他等了两个时辰，走了十里。", "Он ждал два шичэня и прошёл десять ли."), ("張兩拿了五兩銀子。", "Чжан Лян взял пять лянов серебра."), ("這裡是衙門。", "Это ямэнь."),
                   ("他会内力和气功。", "Он знает цигун."), ("屋里有人吗？", "Есть ли кто в доме? Раз ли, два ли."), ("三更，更夫来了。", "Третья стража, пришёл сторож."),
                   ("他走了。", "Он сел на кан."), ("丹田", "Даньтянь")]
        self.assertEqual(name_lines({"丹田": {"ru": "даньтянь", "note": "море ци"}, "衙門": "ямэнь"}, ["丹田丹田衙門衙門"], written), [
            "даньтянь (丹田) — море ци", "ли (里) — мера длины, около 500 м", "лян (兩) — мера веса, 40–50 г; серебро в лянах служило деньгами",
            "стража (更) — ночь делили на пять страж, примерно по два часа", "цигун (气功) — упражнения для дыхания и жизненной силы",
            "шичэнь (时辰) — двенадцатая часть суток, два часа", "ямэнь (衙門) — управа, присутственное место чиновника"])
        # Without a glossary the book still gets the list.
        book = self.folder / "book.txt"
        book.write_text("第一章 雪\n他等了一个时辰。", encoding="utf-8")
        with patch.dict(TEXTS, {"他等了一个时辰。": "Он ждал шичэнь."}):
            self.run_cli(book)
        self.assertIn("\n\nИмена и термины\n\nшичэнь (时辰) — двенадцатая часть суток, два часа", (self.folder / "book.ru.txt").read_text(encoding="utf-8"))

    def test_every_format_gets_the_list(self):
        book = self.folder / "book.txt"
        book.write_bytes(BOOK.replace("\n", "\r\n").encode())
        self.run_cli(book)
        self.assertTrue((self.folder / "book.ru.txt").read_bytes().decode().endswith("\r\n\r\nИмена и термины\r\n\r\nЛи Мэй (李梅) — девушка\r\n"))
        for suffix in (".epub", ".fb2", ".fb2.zip"):
            with self.subTest(suffix):
                # First a book made from the TXT, then a translation of a book in that very format.
                self.assertIn("Запросов к модели: 0.", self.run_cli(book, "-o", str(self.folder / f"made{suffix}")))
                self.assertIn(LIST[1], self.text(self.folder / f"made{suffix}"))
                source = self.folder / f"source{suffix}"
                original = read_book(book)
                original.writer(source, book)(source)
                self.run_cli(source, "-o", str(self.folder / f"result{suffix}"))
                written = self.text(self.folder / f"result{suffix}")
                self.assertIn(LIST[1], written)
                self.assertEqual(read_book(self.folder / f"result{suffix}", with_chapters=True).chapters[-1].title, LIST[0])
        with zipfile.ZipFile(self.folder / "result.epub") as archive:
            self.assertIn("OEBPS/ai-translator-1.xhtml", archive.namelist())
            for name in ("OEBPS/nav.xhtml", "OEBPS/toc.ncx", "OEBPS/content.opf"):
                self.assertIn('"ai-translator-1.xhtml"', archive.read(name).decode())

    def text(self, path):
        if path.suffix == ".fb2":
            return path.read_text(encoding="utf-8").replace("\u00a0", " ")
        with zipfile.ZipFile(path) as archive:
            return "".join(archive.read(name).decode() for name in archive.namelist()).replace("\u00a0", " ")

    def test_a_book_without_such_names_stays_as_it_is(self):
        book = self.folder / "book.txt"
        book.write_text("第一章 雪\n李梅走了。", encoding="utf-8")
        self.assertIn("глава «Имена и термины» не добавлена", self.run_cli(book))
        self.assertNotIn("Имена", (self.folder / "book.ru.txt").read_text(encoding="utf-8"))
        # A fix and a finished part keep the list too.
        book.write_text(BOOK, encoding="utf-8")
        self.run_cli(book)
        for arguments in (("--fix", "Ли Мэй ушла", "--fix-text", "Ли Мэй вышла."), ("--partial",)):
            self.run_cli(book, *arguments)
            name = "book.part.ru.txt" if arguments == ("--partial",) else "book.ru.txt"
            self.assertIn("\n\nИмена и термины\n\nЛи Мэй (李梅) — девушка\n", (self.folder / name).read_text(encoding="utf-8"))
