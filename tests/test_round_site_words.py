"""What a Russian site adds to a chapter, and what a reader of a foreign translation is told about its slips."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.alone import OwnCheck
from ai_translator.cli import main as cli
from ai_translator.site_words import russian_site_line

SITE = """
Читайте на сайте ranobes.com
Переведено группой XYZ
Спасибо за главу!
Перевод: Rainbow Turtle
Редактор: Вася Пупкин
Следующая глава →
<< Предыдущая глава | Оглавление | Следующая глава >>
Поддержать переводчика: 4276 0000
Если вам понравилась глава, ставьте лайк и пишите комментарии!
Подписывайтесь на наш канал в телеграм!
Нашли ошибку? Выделите её и нажмите Ctrl+Enter
*** Конец главы ***
https://vk.com/abc
Данная глава переведена командой «Лунный свет»
Перевод взят с сайта tl.rulate.ru
Глава 5 на novel.tl/book
Большое спасибо за поддержку проекта!
Количество символов: 12 345
Комментарии (15)
Источник: ranobehub.org
Назад | Вперёд
"""
STORY = """
Спасибо!
Спасибо за чай.
Он сказал спасибо за главу семьи.
Глава 5. Начало
Глава семьи вышел вперёд.
Назад!
Назад
Вперёд!
Следующая глава его жизни началась в Пекине.
Переводчик: Он говорит, что не знает вас.
Перевод был точным.
Подпишитесь здесь, пожалуйста.
Конец.
Конец пути
Поддержите его!
Вступайте в армию!
Содержание письма было коротким.
Он вошёл.
Комментарии излишни.
Нашли ошибку в расчётах.
— Спасибо за перевод, — сказал он.
Эта книга была загружена мыслями.
Глава клана: старик Ли
"""
BOOK = """Глава 1. Снег
Он незнаю куда ушёл.
Oн улыбнулся и сел у окна.
Спасибо за главу!
Не смотря на него, она вышла.
Читайте на сайте ranobes.com
- Привет, - сказал он.
"""


class SiteWordsTests(TestCase):
    def setUp(self):
        self.book = Path(self.enterContext(TemporaryDirectory())) / "перевод.txt"
        self.book.write_text(BOOK, encoding="utf-8")

    def run_cli(self, *arguments):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli([*map(str, arguments)]) or 0, 0, output.getvalue())
        return output.getvalue()

    def test_lines_of_a_site(self):
        for line in SITE.strip().splitlines():
            with self.subTest(line):
                self.assertTrue(russian_site_line(line))
        for line in STORY.strip().splitlines():
            with self.subTest(line):
                self.assertFalse(russian_site_line(line))

    def test_long_lines_take_no_time(self):
        started = time.monotonic()
        for line in ("читайте " + "на " * 70, "a" * 150, "<" * 150 + "x", "назад " * 30, "перевод: " + "а" * 150, "спасибо за перевод " + "а " * 60, "а" * 100000):
            russian_site_line(line)
        self.assertLess(time.monotonic() - started, 1)

    def test_the_check_names_them_and_the_slips(self):
        rows = [(pair.place, kind, reason) for pair, kind, reason in OwnCheck(self.book).found]
        self.assertEqual([(2, "spelling", "Опечатка: «незнаю» вместо «не знаю»."), (3, "spelling", "Латинские буквы в русском слове: «Он»."),
                          (4, "site_lines", "Строка сайта или переводчика, не часть книги."), (6, "site_lines", "Строка сайта или переводчика, не часть книги.")], rows)
        self.assertIn("не по-русски: 5. Их исправит команда: ai-translator unite", self.run_cli("check", self.book))

    def test_they_take_no_place_of_a_paragraph(self):
        original = self.book.with_name("книга.txt")
        original.write_text("第一章 雪\n“你好，”他说。\n他不知道。\n雪停了。\n", encoding="utf-8")
        self.book.write_text("Глава 1. Снег\n- Привет, - сказал он...\nОн не знает.\nСпасибо за главу!\nСнег прекратился.\nСледующая глава\n", encoding="utf-8")
        text = self.run_cli("check", original, self.book)
        self.assertIn("Стоит проверить мест: 2 (строки сайта 2).", text)
        self.assertIn("абзац 4\n    Строка сайта или переводчика, не часть книги.\n    Спасибо за главу!", text)
        self.assertIn("абзац 6\n", text)
        self.run_cli("translate", original, "--ready", self.book, "--no-auto-glossary")
        self.assertEqual("Глава 1. Снег\n— Привет, — сказал он…\nОн не знает.\nСнег прекратился.", original.with_name("книга.ru.txt").read_text(encoding="utf-8").strip())

    def test_a_tidy_book_has_none(self):
        output = self.book.with_name("новый.txt")
        text = self.run_cli("unite", self.book, "-o", output, "--tidy")
        self.assertIn("Убрано строк сайта: 2 («Спасибо за главу!»; «Читайте на сайте ranobes.com»).", text)
        self.assertEqual(["Он не знаю куда ушёл.", "Он улыбнулся и сел у окна.", "Не смотря на него, она вышла.", "— Привет, — сказал он."],
                         output.read_text(encoding="utf-8").strip().splitlines()[-4:])
        self.assertNotIn("не по-русски", self.run_cli("check", output))
