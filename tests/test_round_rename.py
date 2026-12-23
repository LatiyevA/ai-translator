"""Round 251: a name gets another spelling in the whole finished book, in every case, with no requests."""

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
from ai_translator.fixes import read_wishes
from ai_translator.provider import Usage
from ai_translator.renaming import Renames, parse_rename

TEXTS = {"陈伟来了。": "Чен Вей пришёл.", "她看见陈伟。": "Она увидела Чена Вея.", "他和陈伟走了。": "Он ушёл с Ченом Веем.", "天亮了。": "Рассвело.",
         "陈明笑了。": "Чен Мин улыбнулся."}


class RenamesTests(TestCase):
    def renamed(self, pairs, text):
        names = Renames(dict(map(parse_rename, pairs)))
        once = names.apply(text)
        self.assertEqual(names.apply(once), once)
        return once

    def test_every_case(self):
        for pair, text, wanted in (
            ("Чен Вей=Чэнь Вэй", "Чен Вей, Чена Вея, Чену Вею, Ченом Веем, Чене Вее", "Чэнь Вэй, Чэня Вэя, Чэню Вэю, Чэнем Вэем, Чэне Вэе"),
            ("Чен Вей=Чэнь Вэй", "ЧЕН ВЕЙ и Чен\u00a0Вей-гэ", "ЧЭНЬ ВЭЙ и Чэнь\u00a0Вэй-гэ"),
            ("Чен Вей=Чэнь Вэй", "Чен Мин, Вей, чен вей, Чен Вейлин", "Чен Мин, Вей, чен вей, Чен Вейлин"),
            ("Чен Вей=Чэнь Вэй", "⟦A1⟧Чена⟦A2⟧ ⟦A3⟧Вея⟦A4⟧ и ⟦A5⟧Чен Вей⟦A6⟧", "⟦A1⟧Чэня⟦A2⟧ ⟦A3⟧Вэя⟦A4⟧ и ⟦A5⟧Чэнь Вэй⟦A6⟧"),
            ("Ли Ган=Линь Ган", "Ли Гана, Ли Ганом, Ли", "Линя Гана, Линем Ганом, Ли"),
            ("Вань=Ли", "Ваня и Ванем", "Ли и Ли"), ("Лида=Линда", "Лиды, Лиде, Лидой", "Линды, Линде, Линдой"),
            ("Фёдор=Пётр", "Федора, Фёдору", "Пётра, Пётру"), ("Синь-эр=Цинь-эр", "Синь-эр", "Цинь-эр"),
            ("Су Вань=Сю Вань", "Су Ваню", "Сю Ваню"), ("меч=клинок", "мечом, Меча", "клиноком, клинока"),
        ):
            with self.subTest(pair=pair, text=text):
                self.assertEqual(self.renamed([pair], text), wanted)
        self.assertEqual(self.renamed(["Чен=Чэнь", "Чен Вей=Чжан Вэй"], "Чен Вей и Чен"), "Чжан Вэй и Чэнь")

    def test_what_cannot_be_done_is_said(self):
        for pair, reason in (("Чен", "записывается так"), ("=Чэнь", "записывается так"), ("Чен Вей=Вэй", "разное число слов"), ("Чен=чен", "совпадают"),
                             ("Чен=Маша", "склоняются по-разному"), ("Ли=Линь", "падеж не узнать"), ("Чен 2=Чэнь 2", "только буквы")):
            with self.subTest(pair), self.assertRaisesRegex(ValueError, reason):
                parse_rename(pair)

    def test_names_follow_to_their_last_spelling(self):
        names = Renames().changed([("Чен", "Чан")]).changed([("Чан", "Чэнь")])
        self.assertEqual(names.pairs, {"Чен": "Чэнь", "Чан": "Чэнь"})
        # The model wrote only «Чен».
        self.assertEqual(names.apply("Чена"), "Чэня")
        self.assertEqual((names.missing([("Чан", "Чэнь")]), names.pairs), ([], {"Чен": "Чэнь"}))
        names = Renames().changed([("Чен", "Чан")]).changed([("Чан", "Чэнь")])
        self.assertEqual(names.changed([("чен", "Чжан")]).pairs, {"Чан": "Чэнь", "чен": "Чжан"})
        self.assertEqual(names.changed([("Чен", "")]).pairs, {"Чан": "Чэнь"})
        # Back to the first spelling: nothing is left to rename.
        self.assertEqual(Renames({"Чен": "Чэнь"}).changed([("Чэнь", "Чен")]).pairs, {"Чэнь": "Чен"})
        with self.assertRaisesRegex(ValueError, "не заменялось"):
            names.changed([("Ван", "")])
        with self.assertRaisesRegex(ValueError, "само заменяется"):
            names.changed([("Ван", "Чен")])


class Backend:
    def __init__(self):
        self.usage = Usage()
        self.payloads = []

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        self.payloads.append(payload)
        if "remark" in payload:
            return {"translations": [{"id": 1, "text": "Чен Вей вошёл."}]}
        return {"translations": [{"id": block["id"], "text": TEXTS[block["text"]]} for block in payload["blocks"]]}


class CommandLineTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.book = self.folder / "book.txt"
        self.book.write_text("\n".join(list(TEXTS)[:4]), encoding="utf-8")
        self.glossary = self.folder / "names.json"
        self.glossary.write_text(json.dumps({"陈伟": {"ru": "Чен Вей", "forms": ["Чена Вея", "Ченом Веем"]}}, ensure_ascii=False), encoding="utf-8")

    def run_cli(self, *arguments, code=0):
        backend, output = Backend(), io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: backend), redirect_stdout(output), redirect_stderr(output):
            try:
                status = cli(["translate", str(self.book), "--no-auto-glossary", "--glossary", str(self.glossary), "--force", *arguments]) or 0
            except SystemExit as stop:
                status = stop.code
        self.assertEqual(status, code, output.getvalue())
        return output.getvalue(), backend.payloads

    def lines(self):
        return (self.folder / "book.ru.txt").read_text(encoding="utf-8").splitlines()

    def test_the_finished_book_and_every_later_run(self):
        self.assertIn("нет перевода этой книги", self.run_cli("--rename", "Чен Вей=Чэнь Вэй", code=1)[0])
        self.run_cli()
        text, payloads = self.run_cli("--rename", "Чен Вей=Чэнь Вэй")
        self.assertEqual(payloads, [])
        self.assertIn("Заменены имена: «Чен Вей» → «Чэнь Вэй» (3).", text)
        self.assertEqual(self.lines(), ["Чэнь Вэй пришёл.", "Она увидела Чэня Вэя.", "Он ушёл с Чэнем Вэем.", "Рассвело."])
        # The next chapter comes with the glossary as it was, and with the new name.
        self.book.write_text("\n".join(TEXTS), encoding="utf-8")
        text, payloads = self.run_cli()
        self.assertEqual(len(payloads), 1)
        self.assertEqual(payloads[0]["glossary"], {"陈伟": "Чен Вей"})
        self.assertEqual(self.lines()[1:], ["Она увидела Чэня Вэя.", "Он ушёл с Чэнем Вэем.", "Рассвело.", "Чен Мин улыбнулся."])
        self.assertIn("(3)", self.run_cli("--rename", "Чэнь Вэй=Чжан Вэй")[0])
        self.assertEqual(self.lines()[1], "Она увидела Чжана Вэя.")
        text, _ = self.run_cli("--rename", "Чжан Вэй=Чен Вей")
        self.assertEqual(self.lines()[1], "Она увидела Чена Вея.")
        self.run_cli("--rename", "Чен Вей=Чэнь Вэй")
        text, _ = self.run_cli("--rename", "Чен Вей=")
        self.assertIn("Прежнее написание возвращено: «Чен Вей».", text)
        self.assertEqual(self.lines()[0], "Чен Вей пришёл.")

    def test_fixes_have_the_new_name_too(self):
        self.run_cli()
        self.run_cli("--rename", "Чен Вей=Чэнь Вэй")
        text, payloads = self.run_cli("--fix", "Чэнь Вэй пришёл", "--remark", "живее")
        self.assertEqual(payloads[0]["draft"], "Чэнь Вэй пришёл.")
        self.assertEqual(self.lines()[0], "Чэнь Вэй вошёл.")
        self.run_cli("--fix", "увидела", "--fix-text", "Она заметила Чэня Вэя.")
        text, _ = self.run_cli("--name-list")
        self.assertNotIn("без обязательных форм", text)
        self.assertEqual(self.lines()[:2], ["Чэнь Вэй вошёл.", "Она заметила Чэня Вэя."])
        self.assertIn("Чэнь Вэй (陈伟)", self.lines()[-1])

    def test_the_list_of_fixes_names_the_renames(self):
        self.run_cli()
        self.run_cli("--rename", "Чен Вей=Чэнь Вэй")
        listed, output = self.folder / "fixes.txt", io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            cli(["inspect", str(self.book), "--save-fixes", str(listed)])
            self.assertIn("Заменены имена: «Чен Вей» → «Чэнь Вэй».", output.getvalue())
            self.assertFalse(listed.exists())
            self.run_cli("--fix", "Рассвело", "--fix-text", "Чен Вей проснулся.")
            cli(["inspect", str(self.book), "--save-fixes", str(listed)])
        self.assertIn('--rename "Чен Вей=Чэнь Вэй"', listed.read_text(encoding="utf-8"))
        self.assertEqual([wish.phrase for wish in read_wishes(listed)], ["天亮了。"])

    def test_the_report_quotes_the_book(self):
        with patch.dict(TEXTS, {"天亮了。": "Чен Вей сказал hello."}):
            self.assertIn("Чен Вей сказал hello", self.run_cli("--proofreading")[0])
            self.run_cli("--rename", "Чен Вей=Чэнь Вэй")
            text, _ = self.run_cli("--proofreading")
        self.assertIn("Чэнь Вэй сказал hello", text)
        self.assertNotIn("Чен Вей сказал", text)

    def test_a_name_that_the_book_does_not_have(self):
        self.run_cli()
        self.assertIn("Имени «Ван Лин» в готовом переводе нет", self.run_cli("--rename", "Ван Лин=Ван Линь", code=1)[0])
        self.assertIn("не заменялось", self.run_cli("--rename", "Чен Вей=", code=1)[0])
        self.assertIn("--rename: Имена", self.run_cli("--rename", "Чен=Маша", code=2)[0])
        self.assertIn("нельзя сочетать", self.run_cli("--rename", "Чен=Чэнь", "--partial", code=2)[0])
        self.assertEqual(self.lines()[0], "Чен Вей пришёл.")

    def test_the_report_offers_the_usual_name_of_a_place(self):
        texts = {"他去了北京。": "Он уехал в Бэйцзин.", "他在陕西。": "Он в Шаньси.", "内蒙古很远。": "До Нэймэнгу далеко."}
        with patch.dict(TEXTS, texts):
            self.book.write_text("\n".join(texts), encoding="utf-8")
            text, _ = self.run_cli("--proofreading")
            self.assertIn("ставит --rename \"Бэйцзин=Пекин\".", text)
            self.assertIn("написание имени 3", text)
            self.assertEqual(self.run_cli("--rename", "Бэйцзин=Пекин")[1], [])
            self.assertEqual(self.lines()[0], "Он уехал в Пекин.")
            text, payloads = self.run_cli("--proofreading")
        self.assertEqual(payloads, [])
        self.assertIn("написание имени 2", text)
        self.assertNotIn("--rename", text)

    def test_a_renamed_slip_is_not_reported_again(self):
        self.glossary.write_text(json.dumps({"陈伟": "Чен Вэй"}, ensure_ascii=False), encoding="utf-8")
        self.assertIn("написание имени", self.run_cli("--proofreading")[0])
        self.run_cli("--rename", "Чен Вей=Чен Вэй")
        self.assertNotIn("написание имени", self.run_cli("--proofreading")[0])

    def test_one_missing_name_does_not_hold_up_the_others(self):
        self.run_cli()
        text, _ = self.run_cli("--rename", "Ван Лин=Ван Линь", "--rename", "Чен Вей=Чэнь Вэй")
        self.assertIn("В готовом переводе нет: «Ван Лин». Остальные имена заменены.", text)
        self.assertEqual(self.lines()[0], "Чэнь Вэй пришёл.")
        text, _ = self.run_cli("--rename", "Ван Лин=", code=1)
        self.assertIn("не заменялось", text)
        self.assertIn("Имён «Ван Лин», «Ли Гон» в готовом переводе нет", self.run_cli(
            "--rename", "Ван Лин=Ван Линь", "--rename", "Ли Гон=Ли Гун", code=1)[0])
