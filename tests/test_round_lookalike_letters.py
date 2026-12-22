"""Round 142: Latin letters that look like Russian ones inside a Russian text."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import unicodedata
from unittest import TestCase

from ai_translator.pipeline import _entries, _normalize_form, _RequiredTerms, _tidy
from ai_translator.tidy import russian_letters, russian_words


class LookalikeTests(TestCase):
    def test_a_mixed_word_is_written_in_russian_letters(self):
        for text, expected in (("Cтарик ушёл", "Старик ушёл"), ("Он yшёл в лeс.", "Он ушёл в лес."),
                               ("⟦A1⟧Oн⟦A2⟧ здесь", "⟦A1⟧Он⟦A2⟧ здесь"), ("Лин-Фэн и Ceрый", "Лин-Фэн и Серый")):
            with self.subTest(text=text):
                self.assertEqual(russian_words(text), expected)

    def test_real_latin_words_stay(self):
        for text in ("VIPы пришли", "IT-отдел", "Hotel California", "группа AC/DC", "SMSка", "⟦A1⟧дом⟦A2⟧", "Нет букв 12"):
            with self.subTest(text=text):
                self.assertEqual(russian_letters(text, "他走了"), text)

    def test_a_one_letter_word_depends_on_the_original(self):
        self.assertEqual(russian_letters("Он пошёл c другом a потом", "他走了"), "Он пошёл с другом а потом")
        self.assertEqual(russian_letters("O чём ты?", "什么"), "О чём ты?")
        for text, source in (("Витамин C полезен", "维生素C"), ("Витамин C полезен", "维生素Ｃ"),
                             ("Плейлист Mister a других", "歌单"), ("точка x на оси", "点")):
            with self.subTest(text=text):
                self.assertEqual(russian_letters(text, source), text)

    def test_letters_with_a_separate_mark_are_joined(self):
        for word in ("Чужой", "ЁЛКА", "ещё и Йод"):
            self.assertEqual(_tidy(unicodedata.normalize("NFD", word), "他", []), word)
        self.assertEqual(russian_letters("за\u0301мок", "他"), "за\u0301мок")

    def test_the_published_text_is_repaired(self):
        self.assertEqual(_tidy("⟦A1⟧Oна⟦A2⟧ ушла c ним", "她和他走了", []), "⟦A1⟧Она⟦A2⟧ ушла с ним")
        self.assertEqual(_tidy("Клан Oс", "Осы", ["Oс"]), "Клан Oс")

    def test_a_glossary_name_is_recognised_and_stored_in_russian_letters(self):
        self.assertEqual(_normalize_form("Лин Cяо"), _normalize_form("Лин Сяо"))
        required = _RequiredTerms({"林霄": {"ru": "Лин Сяо", "forms": [], "strict": True}}, whole_words=True)
        self.assertIsNone(required.missing("林霄走了", "Лин Cяо ушёл"))
        answer = {"entries": [{"zh": "林霄", "ru": "Лин Cяо"}, {"zh": "林霄", "ru": "Лин Сяо"}]}
        self.assertEqual(_entries(answer, ["林霄走了"], {}), {"林霄": "Лин Сяо"})
