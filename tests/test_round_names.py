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
                         ["张三丰 «Чжань Саньфэн», обычно пишут «Чжан Саньфэн»"])
        # 单 is read in several ways, so only the glossary itself can tell.
        self.assertEqual(self.doubts({"单三丰": "Шан Саньфэн", "单伟": "Шань Вэй", "單飛": "Шань Фэй"}), ["单伟 «Шань Вэй», но 单三丰 «Шан Саньфэн»"])

    def test_an_english_spelling_is_named_with_the_usual_one(self):
        for term, written, usual in (
            ("陈伟", "Чен Вей", "Чэнь Вэй"), ("張偉", "Жанг Вей", "Чжан Вэй"), ("孙悟空", "Сун Укун", "Сунь Укун"), ("萧炎", "Ксяо Янь", "Сяо Янь"),
            ("李峰", "Ли Фенг", "Ли Фэн"), ("林黛玉", "Лин Дайюй", "Линь Дайюй"), ("陈默", "Чен Молчаливый", "Чэнь Молчаливый"),
        ):
            with self.subTest(term):
                self.assertEqual(self.doubts({term: written}), [f"{term} «{written}», обычно пишут «{usual}»"])

    def test_the_whole_name_is_read_by_its_characters(self):
        for term, written, usual in (
            ("张三", "Чжан Сан", "Чжан Сань"), ("徐峰", "Сю Фэн", "Сюй Фэн"), ("葉凡", "Е Фан", "Е Фань"), ("林雪", "Линь Сюе", "Линь Сюэ"),
            ("李清云", "Ли Цинюнь", "Ли Цинъюнь"), ("欧阳锋", "Оуян Фен", "Оуян Фэн"), ("諸葛亮", "Чжугэ Лян", None), ("司马懿", "Сыма Йи", None), ("陈龙", "Чен Лонг", "Чэнь Лун"), ("许青", "Ксу Чинг", "Сюй Цин"), ("陈长龙", "Чен Чанглонг", "Чэнь Чанлун"),
            ("慕容晴", "Му Жунцин", "Мужун Цин"), ("王长安", "Ван Чанань", None), ("林动", "Линь Ветер", None), ("叶子", "Е Лист", None),
        ):
            with self.subTest(term):
                self.assertEqual(self.doubts({term: written}), [f"{term} «{written}», обычно пишут «{usual}»"] if usual else [])
        # A name with a character of several readings is judged by its syllables alone.
        self.assertEqual(self.doubts({"王行": "Ван Син", "王乐": "Ван Юэ", "李长生": "Ли Чаншэн"}), [])

    def test_other_names_are_left_alone(self):
        glossary = {"金成": "Ким Чен", "成龙": "Джеки Чан", "孙中山": "Сунь Ятсен", "白虎": "Белый Тигр", "欧阳锋": "Оуян Фэн", "夏侯惇": "Сяхоу Дунь",
                    "徐长安": "Сюй Чанъань", "周恩来": "Чжоу Энь-лай", "蓝忘机": "Лань Ванцзи", "王雪": "Ван Снежинка", "李小龙": "Брюс Ли",
                    "云梦": "Юньмэн Цзян", "黄河": "Река Хуанхэ", "石头": "Каменный Лис", "高山": "Высокая Гора", "谢怜": "Се Лянь",
                    "白小纯": "Бай Сяочунь", "白龙": "Белый Дракон"}
        self.assertEqual(self.doubts(glossary), [])

    def test_a_spelling_that_the_user_chose_stays_for_the_family(self):
        self.assertEqual(self.doubts({"陈伟": "Чен Вэй", "陈明": "Чен Мин"}, {"陈伟"}), [])
        self.assertEqual(self.doubts({"陈伟": "Чен Вэй", "陈明": "Чэнь Мин"}, {"陈伟"}), ["陈伟 «Чен Вэй», но 陈明 «Чэнь Мин»"])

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
                # An answer of an earlier version, which put no name right.
                with patch.object(pipeline, "name_doubts", lambda *_: []):
                    self.assertEqual(cli(["translate", str(book)]) or 0, 0, output.getvalue())
                self.assertEqual(cli(["inspect", str(book)]) or 0, 0)
        self.assertEqual(output.getvalue().count("Проверьте имена, которые собрала модель: 王六 «Вань Лю», обычно пишут «Ван Лю»."), 1)
        self.assertIn('меняет --rename "Вань Лю=Ван Лю".', output.getvalue())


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
                         "Похоже на ошибку в именах: 张三丰 «Чжань Саньфэн», обычно пишут «Чжан Саньфэн».")


@skipIf(QApplication is None, "PySide6 не установлен")
class RepairTests(TestCase):
    def open(self, glossary, **options):
        self.app = QApplication.instance() or QApplication([])
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        path = Path(temporary.name, "terms.json")
        path.write_text(json.dumps(glossary), encoding="utf-8")
        dialog = GlossaryDialog(path, None, **options)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_one_button_writes_the_names_as_russian_books_do(self):
        dialog = self.open({"陈伟": {"ru": "Чен Вей", "note": "юноша", "strict": False}, "李梅": "Ли Мэй",
                            "张三": {"ru": "Жанг Сан", "forms": ["Жанга Сана"]}})
        self.assertFalse(dialog.repair_names.isHidden())
        self.assertEqual(dialog.repair_names.text(), "Исправить имена (1)")
        self.assertIn("陈伟: «Чен Вей» → «Чэнь Вэй»", dialog.repair_names.toolTip())
        self.assertEqual(json.loads(dialog._content())["陈伟"]["ru"], "Чен Вей")
        dialog.repair_names.click()
        self.assertEqual(dialog.message.text(), "Исправлено имён: 1. «Чен Вей» → «Чэнь Вэй».")
        self.assertTrue(dialog.repair_names.isHidden())
        saved = json.loads(dialog._content())
        self.assertEqual(saved["陈伟"], {"ru": "Чэнь Вэй", "forms": [], "note": "юноша", "strict": False})
        self.assertEqual(saved["张三"]["ru"], "Жанг Сан")

    def test_the_button_appears_with_the_terms_that_need_it(self):
        dialog = self.open({"李梅": "Ли Мэй"}, suggestions={"陈伟": "Чен Вей"})
        self.assertTrue(dialog.repair_names.isHidden())
        dialog.add_found.click()
        self.assertFalse(dialog.repair_names.isHidden())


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
