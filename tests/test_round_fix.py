"""Round 144: one paragraph of a finished book is translated again at the reader's word."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import sqlite3
import unicodedata
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.fixes import FIX_PROMPT, _with_markers
from ai_translator.formats import ANCHOR
from ai_translator.provider import Usage

TEXTS = {"第一章 雪": "Глава 1. Снег", "他走了。": "Он ушёл.", "天亮了，雪还在下。": "Рассвело, а снег всё шёл.",
         "她笑了，说：“走吧。”": "— Идём, — засмеялась она.", "他走了，头也不回。": "Он ушёл, не оглянувшись."}
SOURCE = "\n\n".join(["第一章 雪", "他走了。", "天亮了，雪还在下。", "她笑了，说：“走吧。”", "他走了，头也不回。", "他走了。"]) + "\n"


class Backend:
    def __init__(self):
        self.usage = Usage()
        self.fixes = []
        self.requests = 0
        self.answer = "Она ушла, даже не обернувшись."

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        self.requests += 1
        if FIX_PROMPT in instructions:
            self.fixes.append(payload)
            return {"translations": [{"id": 1, "text": self.answer}]}
        return {"translations": [{"id": block["id"], "text": TEXTS[block["text"]]} for block in payload["blocks"]]}


class FixTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.book = self.folder / "книга.txt"
        self.book.write_text(SOURCE, encoding="utf-8")
        self.backend = Backend()

    def run_cli(self, *arguments, command="translate"):
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: self.backend), \
                redirect_stdout(output), redirect_stderr(output):
            code = cli([command, str(self.book), "--no-auto-glossary", *arguments]) or 0
        return code, output.getvalue()

    def translated(self):
        return [line for line in (self.folder / "книга.ru.txt").read_text(encoding="utf-8").splitlines() if line]

    def test_a_fix_changes_one_paragraph_and_stays(self):
        self.assertEqual(self.run_cli()[0], 0)
        before, paid = self.translated(), self.backend.requests
        code, output = self.run_cli("--fix", "ушел, не  оглянувшись", "--remark", "Это женщина.", "--force")
        self.assertEqual(code, 0, output)
        self.assertIn("Было: Он ушёл, не оглянувшись.\nСтало: Она ушла, даже не обернувшись.", output)
        expected = [*before[:4], "Она ушла, даже не обернувшись.", before[5]]
        self.assertEqual(self.translated(), expected)
        self.assertEqual(self.backend.requests, paid + 1)
        payload, = self.backend.fixes
        self.assertEqual((payload["remark"], payload["draft"]), ("Это женщина.", "Он ушёл, не оглянувшись."))
        self.assertTrue(payload["before"].endswith("— Идём, — засмеялась она."))
        self.assertEqual((payload["after"], len(payload["blocks"])), ("Он ушёл.", 1))
        # Later runs, the finished part and another format use the new text without a request.
        for arguments in (["--force"], ["--partial", "--force", "-o", str(self.folder / "книга.ru.txt")]):
            code, output = self.run_cli(*arguments)
            self.assertEqual((code, self.translated(), self.backend.requests), (0, expected, paid + 1), output)
        self.assertIn("Абзацев с исправлениями: 1", self.run_cli("--force")[1])

    def test_a_fix_can_be_repeated_changed_and_taken_back(self):
        self.run_cli()
        self.run_cli("--fix", "не оглянувшись", "--force")
        paid = self.backend.requests
        code, output = self.run_cli("--fix", "не оглянувшись", "--force")
        self.assertEqual((code, self.backend.requests), (0, paid), output)
        self.assertIn("уже исправлен", output)
        self.backend.answer = "Она ушла не прощаясь."
        self.assertEqual(self.run_cli("--fix", "даже не обернувшись", "--force")[0], 0)
        self.assertIn("Она ушла не прощаясь.", self.translated())
        self.assertEqual(self.backend.fixes[-1]["draft"], "Она ушла, даже не обернувшись.")
        self.assertEqual(self.run_cli("--unfix", "ушла не прощаясь", "--force")[0], 0)
        self.assertIn("Он ушёл, не оглянувшись.", self.translated())
        # The reader took the first version back, so the same request is sent again.
        paid, self.backend.answer = self.backend.requests, "Ушла она молча и не оглянулась."
        self.assertEqual(self.run_cli("--fix", "не оглянувшись", "--force")[0], 0)
        self.assertEqual((self.backend.requests, self.translated()[4]), (paid + 1, "Ушла она молча и не оглянулась."))
        self.assertEqual(self.run_cli("--unfix", "Ушла она молча", "--force")[0], 0)
        code, output = self.run_cli("--unfix", "не оглянувшись", "--force")
        self.assertEqual(code, 1)
        self.assertIn("не исправлялся", output)

    def test_equal_paragraphs_are_told_apart_by_a_number(self):
        self.run_cli()
        for phrase, text in (("Он ушёл. #2", "Его не стало."), ("他走了。 #1", "Он вышел.")):
            code, output = self.run_cli("--fix", phrase, "--fix-text", text, "--force")
            self.assertEqual(code, 0, output)
        self.assertEqual((self.translated()[1], self.translated()[5]), ("Он вышел.", "Его не стало."))
        code, output = self.run_cli("--fix", "他走了。 #3", "--fix-text", "Нет", "--force")
        self.assertEqual(code, 1)
        self.assertIn("в книге 2, а указан № 3", output)
        # The list of the fixes finds them again in another cache.
        listed = self.folder / "fixes.txt"
        self.run_cli("--save-fixes", str(listed), command="inspect")
        self.assertIn("他走了。 #1 := Он вышел.\n他走了。 #2 := Его не стало.\n", listed.read_text(encoding="utf-8"))
        state = ("--state", str(self.folder / "other.sqlite"), "--force")
        self.run_cli(*state)
        self.assertEqual(self.translated()[1], "Он ушёл.")
        self.assertEqual(self.run_cli(*state, "--fix-file", str(listed))[0], 0)
        self.assertEqual((self.translated()[1], self.translated()[5]), ("Он вышел.", "Его не стало."))
        self.assertEqual(self.run_cli("--unfix", "他走了。 #2", "--force")[0], 0)
        self.assertEqual((self.translated()[1], self.translated()[5]), ("Он вышел.", "Он ушёл."))

    def test_an_unclear_phrase_changes_nothing(self):
        self.run_cli()
        before, paid = self.translated(), self.backend.requests
        for phrase, message in (("ушёл", "в нескольких абзацах"), ("Он ушёл.", "например: Он ушёл. #2"),
                                ("дракон", "не найдена")):
            with self.subTest(phrase=phrase):
                code, output = self.run_cli("--fix", phrase, "--force")
                self.assertEqual(code, 1)
                self.assertIn(message, output)
        self.assertEqual((self.translated(), self.backend.requests), (before, paid))

    def test_the_original_names_a_paragraph_too(self):
        self.run_cli()
        for phrase in ("他走了，头也…", "头也不回。"):
            with self.subTest(phrase=phrase):
                self.assertEqual(self.run_cli("--fix", phrase, "--force")[0], 0)
                self.assertEqual(self.translated()[4], "Она ушла, даже не обернувшись.")
        self.assertEqual(self.run_cli("--unfix", "头也不回", "--force")[0], 0)
        self.assertEqual(self.translated()[4], "Он ушёл, не оглянувшись.")
        self.assertEqual(self.run_cli("--fix", "他走了", "--force")[0], 1)

    def test_the_reader_may_write_the_text(self):
        self.run_cli()
        paid = self.backend.requests
        code, output = self.run_cli("--fix", "не оглянувшись", "--fix-text", " Он ушёл\nи не обернулся. ", "--force")
        self.assertEqual((code, self.backend.requests), (0, paid), output)
        self.assertEqual(self.translated()[4], "Он ушёл и не обернулся.")
        self.assertEqual(self.run_cli("--fix", "и не обернулся", "--fix-text", " ", "--force")[0], 1)
        self.assertEqual(self.run_cli("--fix", "x", "--fix-text", "y", "--remark", "z")[0], 2)
        self.assertEqual(self.translated()[4], "Он ушёл и не обернулся.")

    def test_decomposed_letters_are_joined(self):
        self.run_cli()
        apart = unicodedata.normalize("NFD", "Он ушёл, мой герой.")
        self.assertEqual(self.run_cli("--fix", "не оглянувшись", "--fix-text", apart, "--force")[0], 0)
        self.assertEqual(self.translated()[4], "Он ушёл, мой герой.")
        remark = unicodedata.normalize("NFD", "Чужой")
        self.assertEqual(self.run_cli("--fix", unicodedata.normalize("NFD", "мой герой"), "--remark", remark, "--force")[0], 0)
        self.assertEqual(self.backend.fixes[-1]["remark"], "Чужой")

    def test_a_fix_without_a_required_form_is_named(self):
        SOURCES = {"李雪走了，头也不回。": "Ли Сюэ ушла, не оглянувшись."}
        with patch.dict(TEXTS, SOURCES):
            self.book.write_text("李雪走了，头也不回。\n", encoding="utf-8")
            terms = self.folder / "terms.json"
            terms.write_text(json.dumps({"李雪": {"ru": "Ли Сюэ", "forms": []}}, ensure_ascii=False), encoding="utf-8")
            self.run_cli("--glossary", str(terms))
            self.assertEqual(self.run_cli("--glossary", str(terms), "--fix", "Ли Сюэ", "--fix-text", "Ли Сюэ исчезла.", "--force")[0], 0)
            self.assertNotIn("обязательных форм", self.run_cli("--glossary", str(terms), "--force")[1])
            terms.write_text(json.dumps({"李雪": {"ru": "Ли Снежка", "forms": []}}, ensure_ascii=False), encoding="utf-8")
            TEXTS["李雪走了，头也不回。"] = "Ли Снежка ушла, не оглянувшись."
            code, output = self.run_cli("--glossary", str(terms), "--force")
        self.assertEqual(code, 0, output)
        self.assertIn("без обязательных форм из глоссария: 1. «Ли Сюэ исчезла.».", output)

    def test_a_list_of_paragraphs(self):
        self.run_cli()
        paid = self.backend.requests
        wishes = self.folder / "замечания.txt"
        wishes.write_text("# глава 1\nне оглянувшись => Это женщина.\n\nдракон\nРассвело, а снег := Светало; шёл снег.\n",
                          encoding="utf-8")
        code, output = self.run_cli("--fix-file", str(wishes), "--force")
        self.assertEqual((code, self.backend.requests), (0, paid + 1), output)
        self.assertEqual(self.translated()[2:5], ["Светало; шёл снег.", "— Идём, — засмеялась она.", "Она ушла, даже не обернувшись."])
        for part in ("Не исправлено «дракон»", "Исправлено абзацев: 2 из 3.", "Запросов к модели: 1."):
            self.assertIn(part, output)
        # The same list again asks for nothing: the paragraphs are fixed already.
        self.assertEqual(self.run_cli("--fix-file", str(wishes), "--force")[0], 0)
        self.assertEqual(self.backend.requests, paid + 1)
        for content, message in (("дракон\nтигр\n", "Ни один абзац"), ("# пусто\n", "нет ни одной фразы"), ("=> x\n", "строка 1")):
            with self.subTest(content=content):
                wishes.write_text(content, encoding="utf-8")
                code, output = self.run_cli("--fix-file", str(wishes), "--force")
                self.assertEqual(code, 1)
                self.assertIn(message, output)

    def test_the_limit_counts_the_whole_list(self):
        self.run_cli()
        wishes = self.folder / "замечания.txt"
        wishes.write_text("не оглянувшись\nРассвело\n", encoding="utf-8")
        code, output = self.run_cli("--fix-file", str(wishes), "--max-calls", "1", "--force")
        self.assertEqual((code, len(self.backend.fixes)), (3, 1), output)
        self.backend.answer = "Светало, шёл снег."
        self.assertEqual(self.run_cli("--fix-file", str(wishes), "--max-calls", "1", "--force")[0], 0)
        self.assertEqual(self.translated()[2:5:2], ["Светало, шёл снег.", "Она ушла, даже не обернувшись."])

    def test_markup_stays_beside_the_same_words(self):
        for marked, text, expected in (
            ("Он ⟦A1⟧быстро⟦A2⟧ ушёл.", "Он очень быстро ушёл домой.", "Он очень ⟦A1⟧быстро⟦A2⟧ ушёл домой."),
            ("Он ⟦A1⟧быстро⟦A2⟧ ушёл.", "Он ⟦тихо ушёл.", None),
            ("Он ⟦A1⟧быстро⟦A2⟧ ушёл.", "Он тихо ушёл.", "Он ⟦A1⟧тихо⟦A2⟧ ушёл."),
            ("⟦A1⟧Да⟦A2⟧", "Нет, никогда", "⟦A1⟧Нет, никогда⟦A2⟧"),
            ("Он ушёл⟦A1⟧Она пришла", "Он ушёл. Она пришла", None),
            ("Он ушёл⟦A1⟧1⟦A2⟧.", "Он вернулся1.", "Он вернулся⟦A1⟧1⟦A2⟧."),
            ("Просто текст", "Другой", "Другой"),
        ):
            with self.subTest(text=text):
                result = _with_markers(marked, text)
                self.assertEqual(ANCHOR.sub("", result), text)
                self.assertEqual(ANCHOR.findall(result), ANCHOR.findall(marked))
                if expected is not None:
                    self.assertEqual(result, expected)

    def test_a_whole_paragraph_is_chosen_over_one_that_contains_it(self):
        TEXTS["天亮了，雪还在下。"], kept = "Рассвело. Он ушёл, не оглянувшись. И снег шёл.", TEXTS["天亮了，雪还在下。"]
        self.addCleanup(TEXTS.__setitem__, "天亮了，雪还在下。", kept)
        self.run_cli()
        self.assertEqual(self.run_cli("--fix", "Он ушёл, не оглянувшись.", "--force")[0], 0)
        self.assertEqual(self.translated()[4], "Она ушла, даже не обернувшись.")

    def test_a_title_changes_wherever_an_epub_repeats_it(self):
        from datetime import datetime, timezone
        from zipfile import ZipFile

        from ai_translator.ebook import novel, write_epub
        book = novel([("第一章 雪", "第一章 雪"), ("她笑了，说：“走吧。”", "她笑了，说：“走吧。”")], {0: (2, "")}, "天亮了，雪还在下。",
                     datetime.now(timezone.utc))
        self.book = self.folder / "книга.epub"
        write_epub(book, self.book)
        self.assertEqual(self.run_cli()[0], 0)
        self.backend.answer = "Глава первая. Метель"
        code, output = self.run_cli("--fix", "Глава 1. Снег", "--force")
        self.assertEqual((code, len(self.backend.fixes)), (0, 1), output)
        self.assertEqual(self.backend.fixes[0]["after"], "— Идём, — засмеялась она.")

        def titles():
            with ZipFile(self.folder / "книга.ru.epub") as archive:
                return [archive.read(name).decode().count("Метель") for name in
                        ("OEBPS/nav.xhtml", "OEBPS/toc.ncx", "OEBPS/part00001.xhtml")]
        self.assertEqual(titles(), [1, 1, 2])
        code, output = self.run_cli("--force")
        self.assertEqual(titles(), [1, 1, 2])
        self.assertIn("Абзацев с исправлениями: 1.", output)
        self.assertEqual(self.run_cli("--unfix", "Метель", "--force")[0], 0)
        self.assertEqual(titles(), [0, 0, 0])

    def test_an_unfinished_book_and_wrong_options_are_refused(self):
        code, output = self.run_cli("--fix", "ушёл")
        self.assertEqual((code, self.backend.requests), (1, 0))
        self.assertIn("нет перевода этой книги", output)
        for arguments in (["--remark", "x"], ["--partial", "--fix", "x"], ["--fix", "x", "--proofreading"], ["--fix", "—"], ["--unfix", ""]):
            with self.subTest(arguments=arguments):
                self.assertEqual(self.run_cli(*arguments)[0], 2)

    def test_the_limit_on_requests_holds_and_a_rejected_answer_changes_nothing(self):
        self.run_cli()
        before = self.translated()
        self.assertEqual(self.run_cli("--fix", "не оглянувшись", "--max-calls", "0", "--force")[0], 3)
        self.backend.answer = "他走了"
        self.assertEqual(self.run_cli("--fix", "не оглянувшись", "--force")[0], 1)
        self.assertEqual(self.translated(), before)

    def test_a_fix_from_another_computer_is_not_used(self):
        self.run_cli()
        self.run_cli("--fix", "не оглянувшись", "--force")
        with closing(sqlite3.connect(pipeline.default_state_path(self.book))) as db, db:
            db.execute("UPDATE fixes SET body = 'Чужой текст.'")
        self.assertEqual(self.run_cli("--force")[0], 0)
        self.assertIn("Он ушёл, не оглянувшись.", self.translated())

    def test_a_sample_shows_the_fix_and_new_chapters_keep_it(self):
        self.run_cli()
        self.run_cli("--fix", "не оглянувшись", "--force")
        self.assertEqual(self.run_cli("--batches", "1", command="sample")[0], 0)
        self.assertIn("Она ушла", (self.folder / "книга.sample.ru.txt").read_text(encoding="utf-8"))
        TEXTS["第二章 山"] = "Глава 2. Гора"
        self.addCleanup(TEXTS.pop, "第二章 山")
        self.book.write_text(SOURCE + "\n第二章 山\n\n天亮了，雪还在下。\n", encoding="utf-8")
        self.assertEqual(self.run_cli("--force")[0], 0)
        self.assertEqual(self.translated()[4], "Она ушла, даже не обернувшись.")
