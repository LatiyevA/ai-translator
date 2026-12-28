"""Chinese punctuation and stray formatting in an accepted translation do not reach the book."""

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
from ai_translator.formats import Unit
from ai_translator.pipeline import Piece, _translations
from ai_translator.provider import Usage
from ai_translator.tidy import russian_dashes, russian_punctuation, russian_quotes, without_formatting

CASES = (
    ("Он ушёл。", "Он ушёл."),
    ("Он сказал：«Пойдём，быстрее！»", "Он сказал: «Пойдём, быстрее!»"),
    ("Она（смеясь）ушла。", "Она (смеясь) ушла."),
    ("Он думал……", "Он думал…"),
    ("В 12：30，на станции", "В 12:30, на станции"),
    ("3，5 метра", "3,5 метра"),
    ("Он читал《Сон》вслух", "Он читал «Сон» вслух"),
    ("«Он читал《Сон》вслух»", "«Он читал „Сон“ вслух»"),
    ("Он——ушёл", "Он — ушёл"),
    ("— Но я——", "— Но я —"),
    ("「Да」，— сказал он。", "«Да», — сказал он."),
    ("Да，⟦A1⟧нет⟦A2⟧。", "Да, ⟦A1⟧нет⟦A2⟧."),
    ("⟦A1⟧Да⟦A2⟧，нет", "⟦A1⟧Да⟦A2⟧, нет"),
    ("Как？！Что", "Как?! Что"),
    ("？", "?"),
    ("Глава １２", "Глава 12"),
    ("А＆Б［1］", "А&Б[1]"),
    ("Он⋯⋯", "Он…"),
    ("Он～", "Он~"),
)
KEPT = (
    "Он ушёл, а она — нет…", "Иероглиф「死」значит «смерть».", "hello。", "【Дзынь! Опыт +3】", "(*^▽^*)", "«О „Сне“ — потом»", "",
)


FORMATTED = (
    ("**Он ушёл.**", "Он ушёл."),
    ("Он *очень* устал, __правда__.", "Он очень устал, правда."),
    ("# Глава 1. Ветер", "Глава 1. Ветер"),
    ("<p>Он <b>ушёл</b>.</p>", "Он ушёл."),
    ("Он ушёл,<br/>она тоже.", "Он ушёл,\nона тоже."),
    ("&laquo;Он&nbsp;ушёл&raquo; &#8212; она", "«Он\u00a0ушёл» — она"),
    ("Он ушёл.\\nОна осталась.", "Он ушёл.\nОна осталась."),
)


class Backend:
    answers: dict = {}
    asked: list = []
    terms: list = []

    def __init__(self, *_args):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        self.asked.append(payload)
        if "entries" in schema["properties"]:
            return {"entries": self.terms}
        return {"translations": [{"id": block["id"], "text": self.answers[block["text"]]} for block in payload["blocks"]]}


def run_book(source, text, glossary=None, arguments=()):
    """The published translation of a one-line TXT book, and the requests made for it."""
    with TemporaryDirectory() as directory:
        book, terms = Path(directory).resolve() / "book.txt", Path(directory).resolve() / "terms.json"
        book.write_text(source + "\n", encoding="utf-8")
        terms.write_text(json.dumps(glossary or {}, ensure_ascii=False), encoding="utf-8")
        Backend.answers, Backend.asked = {source: text}, []
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", Backend), redirect_stdout(output), redirect_stderr(output):
            status = cli(["translate", "--no-auto-glossary", "--glossary", str(terms), *arguments, str(book)])
        if status:
            raise AssertionError(output.getvalue())
        return book.with_suffix(".ru.txt").read_text(encoding="utf-8").strip(), list(Backend.asked)


def translate(source, text, glossary=None):
    return [run_book(source, text, glossary)[0]]


class FormattingTests(TestCase):
    def test_formatting_the_original_lacks_is_dropped(self):
        for text, expected in FORMATTED:
            with self.subTest(text=text):
                self.assertEqual(pipeline._tidy(text, "他走了。", []), expected)
        self.assertEqual(translate("他走了。", "**Он ушёл.**"), ["Он ушёл."])

    def test_signs_of_the_original_stay(self):
        for source, text in (("他打了**两个字。", "Он набрал **два слова**."), ("#今天的风#", "# Ветер сегодня"), ("a<b>c，对吧", "a<b>c, верно?"),
                             ("R&amp;D部", "Отдел R&amp;D"), ("路径C:\\new很长", "Путь C:\\new длинный")):
            with self.subTest(text=text):
                self.assertEqual(without_formatting(text, source), text)
        for text in ("2 * 3 * 4", "Он сказал: *", "№#5", "snake_case_name", "R&D и K&R", "5 < 6, 7 > 3", "* * *", "***"):
            with self.subTest(text=text):
                self.assertEqual(without_formatting(text, "他走了。"), text)

    def test_the_repairs_never_break_a_block(self):
        self.assertEqual(pipeline._tidy("Да &#x27e6;A1⟧ нет", "他走了。", []), "Да &#x27e6;A1⟧ нет")
        self.assertEqual(pipeline._tidy("<p></p>", "他走了。", []), "<p></p>")

    def test_the_requests_keep_the_answer_as_it_came(self):
        text, asked = run_book("他走了。", "- Он **ушёл**。", arguments=("--edit",))
        self.assertEqual(text, "— Он ушёл.")
        self.assertEqual(asked[1]["draft"][0]["text"], "- Он **ушёл**。")


QUOTED = (
    ("“Пойдём”, — сказал он.", "«Пойдём», — сказал он."),
    ('"Пойдём", — сказал он.', "«Пойдём», — сказал он."),
    ('«Он сказал "да" и ушёл»', "«Он сказал „да“ и ушёл»"),
    ("“Он читал “Сон” вслух”", "«Он читал „Сон“ вслух»"),
    ('"Он читал "Сон" вслух"', "«Он читал „Сон“ вслух»"),
    ('"Он сказал: «да»"', "«Он сказал: „да“»"),
    ('⟦A1⟧"Да"⟦A2⟧ — “нет”', "⟦A1⟧«Да»⟦A2⟧ — «нет»"),
)


class QuotationTests(TestCase):
    def test_every_batch_quotes_alike(self):
        for text, expected in QUOTED:
            with self.subTest(text=text):
                self.assertEqual(russian_quotes(text), expected)
                self.assertEqual(russian_quotes(expected), expected)

    def test_unpaired_marks_and_foreign_quotations_stay(self):
        for text in ("“Hello, how are you?”", "“Да, — начал он", '5" экран', '«Да" и "нет»', "«Он читал „Сон“ вслух»",
                     "он „сон“", "«да»", "‘да’"):
            with self.subTest(text=text):
                self.assertEqual(russian_quotes(text), text)

    def test_a_glossary_form_keeps_its_own_marks(self):
        self.assertEqual(translate("他进了龙门客栈。", 'Он вошёл в "Дракон".', {"龙门客栈": '"Дракон"'}), ['Он вошёл в "Дракон".'])
        self.assertEqual(translate("他进了客栈。", 'Он вошёл в "Дракон".', {"客栈": "постоялый двор"}), ["Он вошёл в «Дракон»."])


class DashTests(TestCase):
    def test_a_hyphen_between_spaces_is_a_dash(self):
        for text, expected in (("- Пойдём, - сказал он. - Скорее!", "— Пойдём, — сказал он. — Скорее!"),
                               ("⟦A1⟧- Да⟦A2⟧", "⟦A1⟧— Да⟦A2⟧"), ("Он – врач", "Он — врач"), ("Да,\n- нет", "Да,\n— нет"),
                               ("Он -- врач", "Он — врач"), ("что-то где-то", "что-то где-то"), ("5 - 7 лет", "5 - 7 лет"),
                               ("5–7 лет", "5–7 лет"), ("из-за", "из-за"), ("- Yes, sir", "- Yes, sir")):
            with self.subTest(text=text):
                self.assertEqual(russian_dashes(text, "他走了。"), expected)
        self.assertEqual(russian_dashes("- Яблоки", "- 苹果"), "- Яблоки")
        self.assertEqual(translate("“走吧。”他说。", '- Пойдём, - сказал он.'), ["— Пойдём, — сказал он."])


class CollectedTermTests(TestCase):
    def test_marks_of_a_collected_term_are_repaired_too(self):
        source, text = "他读了红楼梦。", "Он прочёл 《Сон》， и заплакал."
        with TemporaryDirectory() as directory:
            book = Path(directory).resolve() / "book.txt"
            book.write_text(source + "\n", encoding="utf-8")
            output = io.StringIO()
            with patch.object(pipeline, "provider_backend", Backend), patch.object(Backend, "answers", {source: text}), \
                    patch.object(Backend, "terms", [{"zh": "红楼梦", "ru": "《Сон》"}]), \
                    redirect_stdout(output), redirect_stderr(output):
                self.assertEqual(cli(["translate", str(book)]), 0, output.getvalue())
            self.assertEqual(book.with_suffix(".ru.txt").read_text(encoding="utf-8").strip(), "Он прочёл «Сон», и заплакал.")


class TranslatorNoteTests(TestCase):
    def test_a_note_of_the_model_is_left_to_proofreading(self):
        def noted(source, text):
            notes = []
            unit = Unit(source, lambda value: None)
            _translations({"translations": [{"id": 1, "text": text}]}, [Piece(unit, source, True, True, 0, 0)], {}, {},
                          notes, True)
            return [reason for _, reason in notes]

        for text in ("Он ушёл (прим. перев.: игра слов).", "Он ушёл. Примечание переводчика: идиома.", "Да (прим. ред.)"):
            self.assertIn("примечание", noted("他走了。", text)[0], text)
        self.assertEqual(noted("他走了。", "Он принял это к сведению."), [])
        self.assertEqual(noted("（译注：此处为双关）", "(Прим. перев.: здесь игра слов)"), [])


class PunctuationTests(TestCase):
    def test_chinese_marks_become_russian(self):
        for text, expected in CASES:
            with self.subTest(text=text):
                self.assertEqual(russian_punctuation(text), expected)
                self.assertEqual(russian_punctuation(expected), expected)

    def test_russian_text_and_quoted_characters_stay(self):
        for text in KEPT:
            with self.subTest(text=text):
                self.assertEqual(russian_punctuation(text), text)

    def test_the_accepted_answer_is_already_clean(self):
        self.assertEqual(translate("他走了。", "Он ушёл。"), ["Он ушёл."])
        # A rendering from the user's glossary is published as the user wrote it.
        self.assertEqual(translate("甲：乙", "А：Б", {"甲：乙": "А：Б"}), ["А：Б"])


if __name__ == "__main__":
    from unittest import main
    main()
