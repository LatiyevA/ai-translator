"""Round 146: the batches of one book write «ё» alike."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.provider import Usage
from ai_translator.tidy import _YO, uniform_yo

MOST = ["Она ещё спит, а её ребёнок ушёл."] * 3


class YoTests(TestCase):
    def test_the_rarer_spelling_follows_the_book(self):
        self.assertEqual(uniform_yo([*MOST, "Еще рано. ЕЕ черный плащ, все небо."], [])[-1],
                         "Ещё рано. ЕЁ чёрный плащ, все небо.")

    def test_a_book_without_yo_or_with_both_spellings_stays(self):
        for texts in (["Она еще спит, а ее ребенок ушел."] * 9, [*MOST, *["Еще ее нет, он ушел."] * 3], ["Ещё.", "Еще."]):
            with self.subTest(texts=texts[-1]):
                self.assertEqual(uniform_yo(texts, []), texts)

    def test_a_name_from_the_glossary_keeps_its_spelling(self):
        self.assertEqual(uniform_yo([*MOST, "Черный Дракон еще спит."], ["Черный Дракон"])[-1], "Черный Дракон ещё спит.")

    def test_no_word_of_the_list_is_another_word_without_yo(self):
        ambiguous = {"все", "небо", "чем", "нем", "моем", "поем", "берет", "узнает", "признает", "слезы", "звезды", "черт",
                     "мел", "осел", "лет", "мед", "сестры", "жены", "села", "вышел", "выйдет"}
        self.assertFalse(ambiguous & set(_YO))
        self.assertTrue(all(len(plain) == len(word) for plain, word in _YO.items()))

    def test_the_whole_book_is_compared(self):
        class Backend:
            usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                return {"translations": [{"id": block["id"], "text": "Еще снег." if "雪" in block["text"] else MOST[0]}
                                         for block in json.loads(data)["blocks"]]}

        with TemporaryDirectory() as folder:
            book = Path(folder) / "book.txt"
            book.write_text("雪下了。\n" + "".join(f"她还在睡，孩子走了{number}。\n" for number in "一二三四五"), encoding="utf-8")
            output = io.StringIO()
            with patch.object(pipeline, "provider_backend", lambda *_: Backend()), \
                    redirect_stdout(output), redirect_stderr(output):
                self.assertEqual(cli(["translate", "--no-auto-glossary", str(book)]), 0, output.getvalue())
            self.assertTrue(book.with_suffix(".ru.txt").read_text(encoding="utf-8").startswith("Ещё снег.\n"))
