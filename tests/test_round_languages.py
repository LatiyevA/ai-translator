"""A book in another language, an empty one and one under a wrong name are told before anything is paid for."""

import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.checking import read_translation
from ai_translator.cli import main
from ai_translator.languages import other_original, why_no_chinese


class LanguageTests(TestCase):
    def test_the_language_of_a_book(self):
        self.assertEqual(other_original(["彼は家を出て行った。雨が降っていた。誰もいなかった。"]), "японском")
        self.assertEqual(other_original(["그는 집을 나갔다. 비가 왔다. 아무도 없었다."]), "корейском")
        self.assertIsNone(other_original(["他说了一句“さようなら”，转身走了。外面下着大雨，街上一个人也没有。" * 3]))
        self.assertIn("уже на русском", why_no_chinese(["Он ушёл."]))
        self.assertIn("латиницей", why_no_chinese(["He left."]))

    def run_cli(self, *arguments):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = main([str(argument) for argument in arguments])
        return code, output.getvalue()

    def test_what_the_program_says(self):
        with TemporaryDirectory() as folder:
            book = Path(folder, "книга.txt")
            book.write_text("Глава 1\nОн ушёл.\n", encoding="utf-8")
            self.assertIn("Книга уже на русском.", self.run_cli("inspect", book)[1])
            book.write_text("第1章\n" + "彼は家を出て行った。雨が降っていた。\n" * 5, encoding="utf-8")
            self.assertIn("Похоже, книга на японском языке.", self.run_cli("inspect", book)[1])
            book.write_text("", encoding="utf-8")
            self.assertIn("Файл «книга.txt» пуст.", self.run_cli("inspect", book)[1])

    def test_plain_text_under_the_name_of_a_book(self):
        with TemporaryDirectory() as folder:
            for suffix in (".epub", ".fb2", ".pdf", ".docx", ".mobi"):
                book = Path(folder, f"книга{suffix}")
                book.write_text("Глава 1\nОн вошёл в комнату и увидел на столе письмо.\n", encoding="utf-8")
                with self.subTest(suffix=suffix), self.assertRaisesRegex(ValueError, "обычный текст. Переименуйте его в «книга.txt»"):
                    read_translation(book)
