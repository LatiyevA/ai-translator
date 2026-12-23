"""Round 191: slips in the names that the model collected are named before the book is translated with them."""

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
from ai_translator.names import name_doubts
from ai_translator.provider import Usage


class NameTests(TestCase):
    def doubts(self, glossary, approved=()):
        return [str(doubt) for doubt in name_doubts(glossary, approved)]

    def test_one_surname_has_one_spelling(self):
        self.assertEqual(self.doubts({"张三丰": "Чжань Саньфэн", "张伟": "Чжан Вэй", "張飛": "Чжан Фэй", "王五": "Ван У"}),
                         ["张伟 «Чжан Вэй», но 张三丰 «Чжань Саньфэн»"])

    def test_two_people_do_not_share_a_name(self):
        self.assertEqual(self.doubts({"李明": "Ли Мин", "黎明": "Ли Мин"}), ["李明 и 黎明 — оба «Ли Мин»"])
        # The same name in Traditional characters.
        self.assertEqual(self.doubts({"张伟": "Чжан Вэй", "張伟": "Чжан Вэй"}), [])

    def test_words_titles_and_approved_names_are_no_doubts(self):
        self.assertEqual(self.doubts({"张大人": "господин Чжан", "张伟": "Чжан Вэй", "王府": "Княжеский двор", "王五": "Ван У",
                                      "华山": "Гора Хуашань", "华佗": "Хуа То", "金山": "Золотая гора", "金庸": "Цзинь Юн"}), [])
        pair = {"王五": "Ван У", "王六": "Вань Лю"}
        self.assertEqual(self.doubts(pair, pair), [])
        self.assertEqual(len(self.doubts(pair, {"王五"})), 1)


class CommandLineTests(TestCase):
    def test_the_run_names_them_once(self):
        class Backend:
            usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                if "entries" in schema["properties"]:
                    return {"entries": [{"zh": "王五", "ru": "Ван У"}, {"zh": "王六", "ru": "Вань Лю"}]}
                return {"translations": [{"id": block["id"], "text": "Ван У и Вань Лю ушли."} for block in json.loads(data)["blocks"]]}

        with TemporaryDirectory() as directory:
            book = Path(directory, "book.txt")
            book.write_text("王五和王六走了。", encoding="utf-8")
            output = io.StringIO()
            with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
                self.assertEqual(cli(["translate", str(book)]) or 0, 0, output.getvalue())
                self.assertEqual(cli(["inspect", str(book)]) or 0, 0)
        self.assertEqual(output.getvalue().count("Проверьте имена, которые собрала модель: 王五 «Ван У», но 王六 «Вань Лю»."), 1)
