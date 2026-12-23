"""Round 191: slips in the names that the model collected are named before the book is translated with them."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.names import misspelled, name_doubts
from ai_translator.provider import Usage

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from ai_translator.desktop import QApplication
    from ai_translator.desktop_dialogs import GlossaryDialog
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_QT") == "1":
        raise
    QApplication = None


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


@skipIf(QApplication is None, "PySide6 не установлен")
class EditorTests(TestCase):
    def test_the_editor_names_the_doubts_of_the_terms_it_adds(self):
        self.app = QApplication.instance() or QApplication([])
        with TemporaryDirectory() as directory:
            path = Path(directory, "terms.json")
            path.write_text(json.dumps({"张伟": "Чжан Вэй", "王五": "Ван У", "王六": "Вань Лю"}), encoding="utf-8")
            dialog = GlossaryDialog(path, None, suggestions={"张三丰": {"ru": "Чжань Саньфэн", "note": "старик", "strict": False}, "李梅": "Ли Мэй"})
            self.addCleanup(dialog.deleteLater)
            dialog.add_found.click()
        self.assertEqual(dialog.message.text(), "Добавлено терминов: 2. Проверьте переводы и сохраните глоссарий.\n"
                         "Похоже на ошибку в именах: 张伟 «Чжан Вэй», но 张三丰 «Чжань Саньфэн».")


class MisspelledTests(TestCase):
    NAMES = ("Чжан Вэй", "Ли Мэй", "Ли Мин", "Ли Мэн", "Циньюнь", "Сяо Янь", "Чу Фэн", "Синий Клинок", "Облако")

    def test_a_name_one_letter_apart_is_found(self):
        for name, text, written in (("Чжан Вэй", "Но Чжань Вэй ушёл.", "Чжань Вэй"), ("Чжан Вэй", "Чжаню Вэю сказали", "Чжаню Вэю"),
                                    ("Ли Мин", "Ли Минь ушла", "Ли Минь"), ("Циньюнь", "Старик Цинюнь", "Цинюнь"),
                                    ("Циньюнь", "с Циньюном", "Циньюном"), ("Сяо Янь", "Сяо Ян", "Сяо Ян"), ("Чу Фэн", "Чжу Фэн", "Чжу Фэн")):
            with self.subTest(text=text):
                self.assertEqual(misspelled(name, text, self.NAMES), written)

    def test_forms_of_the_name_and_other_names_are_left_alone(self):
        for name, text in (("Чжан Вэй", "К Чжану Вэю подошли"), ("Ли Мин", "Ли Мэн и он"), ("Ли Мин", "с Ли Мином"), ("Циньюнь", "Циньюня"),
                           ("Сяо Янь", "с Сяо Янем"), ("Ли Мэй", "к Ли Мэй"), ("Чжан Вэй", "Ван Вэй"), ("Синий Клинок", "Синего Клинка"),
                           ("Облако", "Облаков"), ("Чжан Вэй", "Чжан Вэй и Чжань Вэй"), ("Чжан Вэй", "Он ушёл"), ("Линь Юй", "Линя Юя"), ("Ли Мэй", "Ли Мэймэй")):
            with self.subTest(text=text):
                self.assertIsNone(misspelled(name, text, self.NAMES))

    def test_the_report_names_the_paragraph(self):
        lines = {"张伟走了。": "Чжань Вэй ушёл.", "张伟笑了。": "Чжан Вэй улыбнулся.", "他来了。": "Чжань Вэй пришёл."}

        class Backend:
            usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                return {"translations": [{"id": block["id"], "text": lines[block["text"]]} for block in json.loads(data)["blocks"]]}

        with TemporaryDirectory() as directory:
            book, terms = Path(directory, "book.txt"), Path(directory, "terms.json")
            book.write_text("\n".join(lines), encoding="utf-8")
            terms.write_text(json.dumps({"张伟": "Чжан Вэй"}), encoding="utf-8")
            output = io.StringIO()
            with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(io.StringIO()):
                self.assertEqual(cli(["translate", "--no-auto-glossary", "--proofreading", "--json-events",
                                      "--glossary", str(terms), str(book)]) or 0, 0, output.getvalue()[-900:])
        row, = (event for event in map(json.loads, output.getvalue().splitlines()) if event.get("status") == "name_misspelled")
        self.assertEqual((row["block"], row["attention"], row["remark"]), (1, True, "Имя 张伟 пишется «Чжан Вэй»."))
        self.assertIn("Вместо «Чжан Вэй» (张伟) в переводе «Чжань Вэй».", row["reason"])
