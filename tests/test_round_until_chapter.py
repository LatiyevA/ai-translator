"""translate --until-chapter takes the first chapters of a long book; the rest comes later without paying twice."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import csv
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.formats import read_book
from ai_translator.provider import Usage

NAMES = {"一": "первая", "二": "вторая", "三": "третья"}


try:
    from PySide6.QtCore import QCoreApplication, QEvent, QSettings
    from PySide6.QtWidgets import QApplication
    from ai_translator.desktop import Window
except ModuleNotFoundError as exc:
    if exc.name not in {"PySide6", "shiboken6"}:
        raise
    QApplication = None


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
        self.assertIn("Осталось глав: 1. Чтобы читать дальше, повторите команду без --until-chapter.", text)
        # One batch holds the whole of this book, and what lies beyond the choice is cut off it.
        self.assertEqual(self.backend.asked, ["第一章雨一。雪一。第二章雨二。雪二。"])
        self.assertEqual(self.read("book.1-2.ru.txt"), "Глава первая\n\nСтрока первая.\nСтрока первая.\n\nГлава вторая\n\nСтрока вторая.\nСтрока вторая.\n\n")
        with (self.directory / "pairs.csv").open(encoding="utf-8-sig", newline="") as table:
            self.assertEqual(len(list(csv.reader(table))), 7)
        status, text = self.run_cli("--until-chapter", 2, command="inspect")
        self.assertIn("Всё уже переведено: новых запросов не будет", text)
        self.assertIn("Абзацев с китайским текстом: 6. Иероглифов: 14.", text.replace("иероглифов", "Иероглифов"))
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
        self.assertIn("Осталось глав: 2. Чтобы читать дальше, повторите команду с --until-chapter 2.", text)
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

    def test_the_plan_of_a_long_book_suggests_the_first_chapters(self):
        long = self.directory / "long.txt"
        long.write_text("".join(f"第{number}章 雨\n\n" + "他走了很久，天色慢慢暗了下来。\n" * 75 + "\n" for number in range(1, 91)), encoding="utf-8")
        config = self.directory / "s.toml"
        wanted = "Книга длинная: глав 90, пакетов "
        for suffix in ("", "parallel"):
            config.write_text(f"batch_chars = 400\n{'parallel = 2' if suffix else ''}", encoding="utf-8")
            text = self.run_cli("--config", config, command="inspect", book=long)[1]
            self.assertIn(wanted, text)
            self.assertIn("--until-chapter 10, а остальное", text)
        for arguments in (["--until-chapter", 20], ["--for", "sample"], ["--for", "glossary"]):
            self.assertNotIn(wanted, self.run_cli("--config", config, *arguments, command="inspect", book=long)[1])
        self.assertNotIn("Книга длинная", self.run_cli(command="inspect")[1])


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class FirstChaptersInTheWindowTests(TestCase):
    def test_the_field(self):
        app = QApplication.instance() or QApplication([])
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        book, other, config = folder / "book.txt", folder / "other.txt", folder / "config.toml"
        for path in (book, other):
            path.write_text("第一章\n雨。\n", encoding="utf-8")
        with patch("ai_translator.desktop.QSettings", return_value=QSettings(str(folder / "desktop.ini"), QSettings.Format.IniFormat)):
            window = Window()
        try:
            window.source.setText(str(book))
            self.assertEqual((window.until.text(), Path(window.output.placeholderText()).name), ("Последнюю", "book.ru.txt"))
            self.assertNotIn("--until-chapter", " ".join(window._arguments("translate", config, book, folder / "x.txt", [])))
            window.until.setValue(50)
            self.assertEqual(Path(window.output.placeholderText()).name, "book.1-50.ru.txt")
            for action in ("translate", "partial", "read", "inspect", "glossary"):
                self.assertIn("--until-chapter=50", window._arguments(action, config, book, folder / "x.txt", []), action)
            window.operation.setCurrentIndex(window.operation.findData("sample"))
            self.assertTrue(window.until.isHidden())
            self.assertNotIn("--until-chapter=50", window._arguments("sample", config, book, folder / "x.txt", []))
            # Another book has another number of chapters.
            window.source.setText(str(other))
            self.assertEqual(window.until.value(), 0)
        finally:
            window.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()
