"""Set phrases that the translation repeats too often."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.phrases import Phrases
from ai_translator.provider import Usage

try:
    from PySide6.QtWidgets import QApplication
    from ai_translator.desktop_reading import ReadingView
except ModuleNotFoundError as exc:
    if exc.name not in {"PySide6", "shiboken6"}:
        raise
    QApplication = None


class PhraseTests(TestCase):
    def worn(self, *lines, times=20):
        phrases = Phrases()
        for number in range(times):
            for line in lines:
                phrases.read(line)
            phrases.read(f"{'абвгдежзиклмнопрсту'[number % 19] * 5} {'абвгдежзиклмнопрсту'[number % 17] * 6}")
        return phrases.worn()

    def test_one_phrase_in_all_its_forms(self):
        self.assertEqual(self.worn("Он покачал головой.", "Она покачала головой и вышла."), [("покачал головой", 40)])
        self.assertEqual(self.worn("Уголки его губ приподнялись."), [("уголки его губ приподнялись", 20)])
        self.assertEqual(self.worn("В его глазах мелькнул холодный блеск."), [("в его глазах мелькнул", 20)])

    def test_names_terms_and_small_words_are_no_phrases(self):
        for line in ("Там Чжан Вэй вошёл.", "Сюаньюань Фэйфэй. Это Сюаньюань Фэйфэй.", "Духовная энергия была сильна.", "Старший брат! Младшая сестра!", "Он сказал, что был там.", "«Да», — сказал он.",
                     "Сила воли — дело тела."):
            with self.subTest(line):
                self.assertEqual(self.worn(line), [])

    def test_a_few_times_or_a_long_book(self):
        self.assertEqual(self.worn("Он покачал головой.", times=11), [])
        phrases = Phrases()
        for _ in range(20):
            phrases.read("Он покачал головой.")
        for number in range(20000):
            phrases.read(f"Шаг. {chr(1072 + number % 32) * 4} {chr(1072 + number % 31) * 4} {chr(1072 + number % 29) * 4} сад дом лес пар дым.")
        self.assertEqual(phrases.worn(), [])

    def test_the_report(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        book = folder / "book.txt"
        book.write_text("".join(f"他摇了摇头，{character}。\n" for character in "雪雨风云山河月日星水火木金土石花"), encoding="utf-8")

        class Backend:
            usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                return {"translations": [{"id": block["id"], "text": f"Он покачал головой, {'абвгдежзиклмнопр'['雪雨风云山河月日星水火木金土石花'.index(block['text'][-2])] * 3}."}
                                         for block in json.loads(data)["blocks"]]}

        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", "--no-auto-glossary", "--proofreading", str(book)]) or 0, 0, output.getvalue())
        self.assertIn("слишком часто: «покачал головой» (16).", output.getvalue())


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class PhrasesInTheWindowTests(TestCase):
    def test_a_choice_finds_the_places(self):
        app = QApplication.instance() or QApplication([])
        view = ReadingView()
        try:
            view.show()
            view.set_pairs([("", "雪。", "Снег."), ("", "他。", "Он покачал головой."), ("", "雨。", "Дождь."), ("", "她。", "И он покачал головой.")])
            self.assertTrue(view.worn.isHidden())
            view.set_worn([("покачал головой", 40), ("холодно хмыкнул", 12)])
            first, second = view.worn.menu().actions()
            self.assertEqual((view.worn.isHidden(), first.text(), second.text()), (False, "«покачал головой» · 40", "«холодно хмыкнул» · 12"))
            first.trigger()
            self.assertEqual((view.table.currentRow(), view.found.text()), (1, "1 из 2"))
            first.trigger()
            self.assertEqual((view.table.currentRow(), view.found.text()), (3, "2 из 2"))
            second.trigger()
            self.assertEqual(view.found.text(), "Не найдено")
            view.set_pairs([("", "雪。", "Снег.")])
            self.assertTrue(view.worn.isHidden())
        finally:
            view.close()
            view.deleteLater()
            app.processEvents()
