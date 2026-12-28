"""Round 224: --mend translates the paragraphs with a sure slip again, once, and keeps what is right."""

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
from ai_translator.pipeline import Piece
from ai_translator.proofreading import Proofreading
from ai_translator.provider import ProviderError, Usage

TEXTS = {"李梅走了三十五步。": "Ли Мэй прошёл 35 шагов.", "张伟笑了。": "Чжан Вэй улыбнулся.", "张伟说好。": "Чжань Вэй согласился.",
         "他打开门。": "Он открыл door и вышел.", "天亮了。": "Рассвело."}
GLOSSARY = {"李梅": {"ru": "Ли Мэй", "strict": False, "note": "девушка"}, "张伟": "Чжан Вэй"}


class Backend:
    def __init__(self, fixes):
        self.usage = Usage()
        self.fixes = fixes
        self.remarks = []

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        if "remark" in payload:
            self.remarks.append(payload["remark"])
            answer = self.fixes[payload["blocks"][0]["text"]]
            if isinstance(answer, Exception):
                raise answer
            return {"translations": [{"id": 1, "text": answer}]}
        return {"translations": [{"id": block["id"], "text": TEXTS[block["text"]]} for block in payload["blocks"]]}


class MendingTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.book = self.folder / "book.txt"
        self.book.write_text("\n".join(TEXTS), encoding="utf-8")
        self.glossary = self.folder / "names.json"
        self.glossary.write_text(json.dumps(GLOSSARY, ensure_ascii=False), encoding="utf-8")

    def run_cli(self, fixes, *arguments, code=0):
        output, backend = io.StringIO(), Backend(fixes)
        with patch.object(pipeline, "provider_backend", lambda *_: backend), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["translate", str(self.book), "--no-auto-glossary", "--glossary", str(self.glossary), "--force",
                                  *arguments]) or 0, code, output.getvalue())
        return output.getvalue(), backend.remarks

    def lines(self):
        return (self.folder / "book.ru.txt").read_text(encoding="utf-8").splitlines()

    def test_doubts_of_the_chosen_kinds_are_translated_again_too(self):
        answers = {"李梅走了三十五步。": "Ли Мэй прошла 53 шага.", "张伟笑了。": "Чжан Вэй улыбнулся.", "张伟说好。": "Чжан Вэй согласился.", "他打开门。": "Он открыл дверь.",
                   "天亮了。": "Рассвело."}
        with patch.dict(TEXTS, {"李梅走了三十五步。": "Ли Мэй прошла 53 шага.", "天亮了。": "Стемнело."}):
            text, remarks = self.run_cli(answers, "--mend-of", "meaning_changed,number_changed")
            self.assertEqual(len(remarks), 4)
            self.assertIn("Мест для исправления: 4, исправлено сразу: 3.", text)
            # The same number came again: the paragraph stays, the doubt too, and nobody asks a second time.
            self.assertEqual(self.lines()[0], "Ли Мэй прошла 53 шага.")
            self.assertEqual(self.lines()[-1], "Рассвело.")
            self.assertIn("числа и единицы 1", text)
            text, remarks = self.run_cli(answers, "--mend-of", "meaning_changed,number_changed")
            self.assertEqual(remarks, [])
        self.assertIn("--mend-of не исправляет latin_left", self.run_cli({}, "--mend-of", "latin_left", code=2)[0])

    def test_the_sure_slips_go_and_the_book_remembers_it(self):
        fixes = {"李梅走了三十五步。": "Ли Мэй прошла 53 шага.", "张伟说好。": "Чжан Вэй согласился.", "他打开门。": "Он открыл door."}
        text, remarks = self.run_cli(fixes, "--mend", "--save-doubts", str(self.folder / "doubts.txt"))
        self.assertEqual(remarks, ["Ли Мэй — женщина.", "Имя 张伟 пишется «Чжан Вэй».", "Напиши «door» по-русски."])
        self.assertEqual(self.lines(), ["Ли Мэй прошла 53 шага.", "Чжан Вэй улыбнулся.", "Чжан Вэй согласился.", "Он открыл door и вышел.", "Рассвело."])
        self.assertIn("Явных ошибок: 3, исправлено сразу: 2.", text)
        self.assertIn("Запросов к модели: 4.", text)
        # The new text of the first paragraph has another number; the third slip stays on the list.
        self.assertIn("числа и единицы 1, латиница 1", text)
        self.assertNotIn("в мужском роде", text)
        doubts = (self.folder / "doubts.txt").read_text(encoding="utf-8")
        self.assertIn("他打开门。 => Напиши «door» по-русски.", doubts)
        self.assertIn("李梅走了三十五步。 => ", doubts)
        self.assertNotIn("张伟", doubts)
        # The same command again asks for nothing: the failed answer is known too.
        text, remarks = self.run_cli({}, "--mend")
        self.assertEqual((remarks, self.lines()[0]), ([], "Ли Мэй прошла 53 шага."), text)
        # What the reader has returned to the first translation is left alone.
        self.run_cli({}, "--unfix", "согласился")
        text, remarks = self.run_cli({}, "--mend")
        self.assertEqual((remarks, self.lines()[2]), ([], "Чжань Вэй согласился."), text)

    def test_grammar_and_literal_sayings_go_by_themselves(self):
        self.book.write_text("他说不去。\n她吃醋了。\n天亮了。", encoding="utf-8")
        with patch.dict(TEXTS, {"他说不去。": "Он сказала, что не пойдёт.", "她吃醋了。": "Она поела уксуса."}):
            text, remarks = self.run_cli({"他说不去。": "Он сказал, что не пойдёт.", "她吃醋了。": "Она приревновала."}, "--mend")
            self.assertEqual(["Слова не согласуются: «Он сказала».", "В оригинале выражение 吃醋, оно говорит про ревность, а в переводе дословно «уксуса»."], remarks)
            self.assertEqual(["Он сказал, что не пойдёт.", "Она приревновала.", "Рассвело."], self.lines(), text)
            # The model may insist, and then the reader decides.
            state = str(self.folder / "other.sqlite3")
            self.run_cli({"他说不去。": "Он сказала: не пойдёт.", "她吃醋了。": "Она выпила уксус."}, "--mend", "--state", state)
            self.assertEqual("Он сказала, что не пойдёт.", self.lines()[0])

    def test_a_text_that_breaks_off_is_finished(self):
        source = "他在门口站了很久，然后走了。"
        self.book.write_text(f"{source}\n天亮了。", encoding="utf-8")
        with patch.dict(TEXTS, {source: "Он долго стоял у двери, а потом"}):
            text, remarks = self.run_cli({source: "Он долго стоял у двери, а потом ушёл."}, "--mend")
            self.assertEqual(remarks, ["Перевод обрывается посреди фразы: переведи абзац до конца."])
            self.assertEqual(self.lines(), ["Он долго стоял у двери, а потом ушёл.", "Рассвело."], text)
            self.assertIn("Явных ошибок: 1, исправлено сразу: 1.", text)
            # A new answer that breaks off as well changes nothing.
            state = str(self.folder / "other.sqlite3")
            text, _ = self.run_cli({source: "Он стоял у двери и"}, "--mend", "--state", state)
            self.assertEqual(self.lines()[0], "Он долго стоял у двери, а потом", text)

    def test_a_spent_limit_leaves_a_whole_book(self):
        fixes = {"李梅走了三十五步。": "Ли Мэй прошла 35 шагов.", "张伟说好。": ProviderError("Лимит исчерпан.")}
        text, remarks = self.run_cli(fixes, "--mend")
        self.assertEqual(len(remarks), 2)
        self.assertIn("исправлено сразу: 1. Остальные ждут следующего запуска: Лимит исчерпан.", text)
        self.assertEqual(self.lines()[:3], ["Ли Мэй прошла 35 шагов.", "Чжан Вэй улыбнулся.", "Чжань Вэй согласился."])
        text, remarks = self.run_cli({"他打开门。": "Он открыл дверь и вышел."}, "--mend", "--max-calls", "0")
        self.assertEqual(remarks, [])
        self.assertIn("Остальные ждут следующего запуска", text)

    def test_every_place_of_a_slip_and_only_a_settled_gender(self):
        rows = []
        report = Proofreading(rows.append)
        glossary = {"李梅": "Ли Мэй", "张伟": "Чжан Вэй"}
        texts = ["Ли Мэй сказала."] * 8 + ["Ли Мэй сказал.", "Он открыл door."] + ["Он закрыл door."] * 5 + ["Чжан Вэй сказал."] * 3 + ["Чжан Вэй сказала."] * 2
        units = [Unit("他走了。", lambda text: None) for _ in texts]
        group = [Piece(unit, unit.source, True, True, 0, 0, address=(1, number, 1)) for number, unit in enumerate(units, 1)]
        report.characters(group, texts, glossary)
        report.latin_words(group, [unit.source for unit in units], texts, glossary)
        report.finish(glossary)
        self.assertEqual([(piece.address[1], remark) for piece, remark in report.mendable()],
                         [(9, "Ли Мэй — женщина."), *((number, "Напиши «door» по-русски.") for number in range(10, 16))])
        self.assertEqual([(row["block"], row.get("sure", False)) for row in rows if row["status"] == "gender_changes"],
                         [(9, True), (19, False), (20, False)])
        self.assertFalse(report.still_wrong(group[8], "Ли Мэй сказала.", glossary))
        self.assertTrue(report.still_wrong(group[8], "Ли Мэй ответил.", glossary))

    def test_it_has_no_meaning_for_a_finished_part(self):
        self.assertIn("--mend", self.run_cli({}, "--mend", "--partial", code=2)[0])


if __name__ == "__main__":
    from unittest import main
    main()
