"""Round 175: spaces, dashes and marks around the words of a finished book."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.pipeline import _tidy
from ai_translator.tidy import russian_spacing


class SpacingTests(TestCase):
    def test_marks_get_the_spaces_of_a_printed_book(self):
        for text, expected in (
            ("Идём !", "Идём!"), ("Он ушёл ,а она осталась .", "Он ушёл, а она осталась."), ("Он сказал :«Идём»", "Он сказал: «Идём»"),
            ("Что?Нет,не так.Она ушла.", "Что? Нет, не так. Она ушла."), ("« Идём »", "«Идём»"), ("Он ( Ли Мин ) ушёл", "Он (Ли Мин) ушёл"),
            ("Что!?", "Что?!"), ("Он сказал......", "Он сказал…"), ("Кто там?..", "Кто там?.."), ("Он  ушёл.  Она.", "Он ушёл. Она."),
            ("Он у\u00adшёл\u200b.", "Он ушёл."), ("—Идём,— сказал он.", "— Идём, — сказал он."), ("-Идём,- сказал он.", "— Идём, — сказал он."),
            ("⟦A1⟧–Идём!⟦A2⟧ –сказал он.", "⟦A1⟧— Идём!⟦A2⟧ –сказал он."), ("«Идём»,—сказал он.", "«Идём», — сказал он."),
            ("Ли Мин—лучший.", "Ли Мин — лучший."), ("Да.\n—Нет.", "Да.\n— Нет."),
        ):
            with self.subTest(text=text):
                self.assertEqual(_tidy(text, "他说。", []), expected)
                self.assertEqual(_tidy(expected, "他说。", []), expected)

    def test_a_word_written_twice(self):
        for text, wanted in (("Он жил в в доме и и ждал.", "Он жил в доме и ждал."), ("На на столе", "На столе"),
                             ("В-в воду!", "В-в воду!"), ("да да", "да да"), ("И… и он ушёл", "И… и он ушёл"), ("из избы", "из избы"), ("Он пришёл с С. Ли.", "Он пришёл с С. Ли.")):
            with self.subTest(text):
                self.assertEqual(russian_spacing(text, "他"), wanted)

    def test_the_words_of_the_author_go_on_with_the_sentence(self):
        for text, wanted in (
            ("— Идём. — сказал он.", "— Идём, — сказал он."), ("— Идём, — Сказала она.", "— Идём, — сказала она."),
            ("«Идём». — усмехнулась она.", "«Идём», — усмехнулась она."), ("— Ну да. — произнесла она. — Пора.", "— Ну да, — произнесла она. — Пора."),
            ("— Да. — согласились они.", "— Да, — согласились они."), ("— Конечно. — согласились они.", "— Конечно, — согласились они."),
        ):
            with self.subTest(text):
                self.assertEqual(russian_spacing(text, "他"), wanted)
        for text in ("— Идём! — сказал он.", "— Идём. — Сказал он тебе?", "— И т. д. — сказал он.", "— Идём, — Сяо Мин улыбнулся.",
                     "— Да, — Сказалось время.", "— Идём, — ОТВЕТИЛ он.", "Это год. — сказочный."):
            with self.subTest(text):
                self.assertEqual(russian_spacing(text, "他"), text)
        self.assertEqual(russian_spacing("— Идём. — сказал он.", "A-1 — 他"), "— Идём. — сказал он.")

    def test_other_signs_stay(self):
        for text in ("Он улыбнулся :)", "Файл .txt и сайт пример.рф", "В 12:30, на 3,5 минуты", "Он вышел …и вернулся", "А-а-а!!!",
                     "Кто-то из Нью-Йорка", "в 1998–2005 годах", "т.е. он, и т.д.", "А. С. Пушкин", "What ? No,no !?", "Москва–Пекин",
                     "Счёт 5 : 3", "-ый", "№ 1, 5 %"):
            with self.subTest(text=text):
                self.assertEqual(_tidy(text, "他说。", []), text)
        self.assertEqual(_tidy("Код  12", "编号  12", []), "Код  12")
        self.assertEqual(_tidy("-Аш–Би", "-A–B", []), "-Аш–Би")
