"""Chapters translated apart from each other get headings of one form."""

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
from ai_translator.headings import parse_heading, uniform_headings
from ai_translator.provider import Usage

BOOK = (
    ("第一章 风起", "Глава 1. Поднялся ветер", None),
    ("第二章 雨", "Глава 2. Дождь", None),
    ("第三章 雪", "Глава третья: снег", "Глава 3. Снег"),
    ("第四章 山", "Глава 4 — Гора", "Глава 4. Гора"),
    ("第五章 水", "Глава 5 Вода", "Глава 5. Вода"),
    ("第六章 火", "Раздел 6: огонь", "Глава 6. Огонь"),
    ("第七章 归", "Глава 7. Возвращение", None),
)


def uniform(pairs):
    return uniform_headings([parse_heading(source, text) for source, text in pairs])


class HeadingTests(TestCase):
    def test_the_common_form_wins(self):
        self.assertEqual(uniform([(source, text) for source, text, _ in BOOK]), [expected for *_, expected in BOOK])

    def test_words_are_kept_when_most_headings_use_them(self):
        pairs = [("第一章 风", "Глава первая. Ветер"), ("第二章 雨", "Глава вторая. Дождь"), ("第三章 雪", "Глава третья. Снег"),
                 ("第二十四章 山", "Глава двадцать четвёртая: гора"), ("第五章 水", "Глава 5: вода")]
        self.assertEqual(uniform(pairs), [None, None, None, "Глава двадцать четвёртая. Гора", "Глава 5. Вода"])

    def test_every_unit_has_a_form_of_its_own(self):
        pairs = [("第一卷 风", "Том 1: Ветер"), ("第一章 风", "Глава 1. Ветер"), ("第二章 雨", "Глава 2. Дождь"),
                 ("第三章 雪", "Глава 3. Снег"), ("第四章", "Глава 4"), ("第五章", "Глава пятая")]
        self.assertEqual(uniform(pairs), [None] * 6)

    def test_no_clear_form_changes_nothing(self):
        pairs = [("第一章 风", "Глава 1. Ветер"), ("第二章 雨", "Глава 2. Дождь"), ("第三章 雪", "Глава 3. Снег"),
                 ("第四章 山", "Глава 4: Гора"), ("第五章 水", "Глава 5: Вода")]
        self.assertEqual(uniform(pairs), [None] * 5)

    def test_a_title_without_a_full_stop_and_quotes_of_its_own(self):
        pairs = [("第一章 风", "Глава 1. Ветер."), ("第二章 雨", "Глава 2. дождь"), ("第三章 雪", "Глава 3. «Снег»"), ("第四章 山", "Глава 4. Гора и т. д."),
                 ("第五章 “水”", "Глава 5. «Вода»"), ("第六章 火。", "Глава 6. Огонь."), ("第七章 归", "Глава 7. Кто там?.."), ("第八章 归", "Глава 8. Дом «У реки»")]
        self.assertEqual(uniform(pairs), ["Глава 1. Ветер", "Глава 2. Дождь", "Глава 3. Снег", None, None, None, None, None])
        # A single chapter is mended as well, and a book that quotes its titles keeps the quotes.
        self.assertEqual(uniform([("第一章 风", "Глава 1. ветер.")]), ["Глава 1. Ветер"])
        pairs = [("第一章 风", "Глава 1. «Ветер»"), ("第二章 雨", "Глава 2. «Дождь»"), ("第三章 雪", "Глава 3. «Снег»"), ("第四章 山", "Глава 4. Гора"),
                 ("第五章 水", "Глава 5. Дом «У реки»")]
        self.assertEqual(uniform(pairs), [None, None, None, "Глава 4. «Гора»", None])

    def test_other_texts_are_not_headings(self):
        for source, text in (("第三天", "День 3"), ("第五章 水", "Глава 6. Вода"), ("第五章 水", "Вода"), ("第五章 水", "Глава 5"),
                             ("第五章 水", "Глава пятая вода"), ("他读完了第五章 水", "Глава 5. Вода"), ("第五章 水", "⟦A1⟧Глава 5. Вода")):
            with self.subTest(text=text):
                self.assertIsNone(parse_heading(source, text))

    def test_the_book_gets_the_headings_and_its_text(self):
        texts = {source: text for source, text, _ in BOOK} | {"他走了。": "Он ушёл."}

        class Backend:
            def __init__(self, *_args):
                self.usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                return {"translations": [{"id": block["id"], "text": texts[block["text"]]}
                                         for block in json.loads(data)["blocks"]]}

        with TemporaryDirectory() as directory:
            book = Path(directory).resolve() / "book.txt"
            book.write_text("\n\n".join(f"{source}\n\n他走了。" for source, *_ in BOOK) + "\n", encoding="utf-8")
            for arguments in (["--parallel", "3"], ["--partial", "--parallel", "3"]):
                output = io.StringIO()
                with patch.object(pipeline, "provider_backend", Backend), redirect_stdout(output), redirect_stderr(output):
                    self.assertEqual(cli(["translate", "--no-auto-glossary", *arguments, str(book)]), 0, output.getvalue())
            expected = "\n\n".join(f"{changed or text}\n\nОн ушёл." for _, text, changed in BOOK)
            for suffix in (".ru.txt", ".part.ru.txt"):
                self.assertEqual(book.with_suffix(suffix).read_text(encoding="utf-8").strip(), expected)


if __name__ == "__main__":
    from unittest import main
    main()
