"""Round 194: proofreading finds the places where a character changes gender."""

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
from ai_translator.gender import GenderUse, noted_gender
from ai_translator.provider import Usage

WOMAN = ["Ли Мэй тихо сказала: «Да».", "— Нет, — сказала Ли Мэй.", "Он ушёл, а Ли Мэй осталась.", "Ли Мэй не ответила."]


class GenderTests(TestCase):
    def doubts(self, *texts, names=("Ли Мэй", "Ли Мин")):
        use = GenderUse(names)
        for number, text in enumerate(texts):
            use.read(text, number)
        return [(doubt.place, doubt.name, doubt.verb, doubt.feminine) for doubt in use.doubts()]

    def test_the_rare_gender_is_named_at_its_place(self):
        self.assertEqual(self.doubts(*WOMAN, "«Нет», — ответил Ли Мэй.", "Ли Мэй опустил глаза."),
                         [(4, "Ли Мэй", "ответил", False), (5, "Ли Мэй", "опустил", False)])
        self.assertEqual(self.doubts(*(f"Ли Мин {verb}." for verb in ("ушёл, а потом вернулся", "произнёс речь", "помог", "рассмеялась", "молчал"))),
                         [(3, "Ли Мин", "рассмеялась", True)])

    def test_a_name_that_is_not_the_subject_says_nothing(self):
        self.assertEqual(self.doubts(*WOMAN, "За Ли Мэй пришёл отец.", "— Нет, — ответил он Ли Мэй.", "Отец Ли Мэй ушёл.",
                                     "— Нет, — сказал Ли Мэй отец.", "Ли Мэй, стол накрыт.", "Ли Мэй пол подметала.", "Ли Мэйлин сказал."), [])

    def test_a_verb_may_have_another_subject_beside_a_name_without_cases(self):
        self.assertEqual(self.doubts(*WOMAN, "Ли Мэй увидел стражник.", "Ли Мэй вёл под руку отец.", "Ли Мэй нравился дождь.", "Ли Мэй достался меч.",
                                     "Ли Мэй разбудил шум.", "Ли Мэй охватил ужас.", "Ли Мэй вдруг пришёл в голову ответ.", "Ли Мэй остановил Чжан Вэй.",
                                     "Ли Мэй был нужен плащ.", "Ли Мэй никто не звал.", "— Туда, — заметил Ли Мэй."), [])
        slips = ("Ли Мэй ушел.", "Ли Мэй взял меч.", "Ли Мэй обернулся.", "Ли Мэй бросился прочь.", "Ли Мэй уже не мог ждать.", "Ли Мэй лёг.")
        self.assertEqual([place for place, *_ in self.doubts(*WOMAN, *WOMAN, *slips)], list(range(8, 14)))

    def test_words_that_look_like_a_verb_are_passed_over(self):
        self.assertEqual(self.doubts("Ли Мин сначала подумал.", "Ли Мин едва не упал.", "Ли Мин сам пришёл.", "Ли Мин потом ушёл.",
                                     "Ли Мин сначала ничего не сказала."), [(4, "Ли Мин", "сказала", True)])

    def test_few_mentions_or_an_even_split_settle_nothing(self):
        self.assertEqual(self.doubts("Ли Мэй ушла.", "Ли Мэй пришла.", "Ли Мэй сказал."), [])
        self.assertEqual(self.doubts("Ли Мэй ушла.", "Ли Мэй пришла.", "Ли Мэй ушёл.", "Ли Мэй пришёл."), [])
        self.assertEqual(self.doubts(*WOMAN, "Ли Мэй ушёл.", names=("гора", "ли Мэй")), [])

    def test_the_note_of_the_glossary_settles_it(self):
        for note, woman in (("Девушка, говорит язвительно", True), ("старик, ворчит", False), ("Пол: женский. Лекарь", True), ("пол — м", False),
                            ("юноша, влюблён в девушку", False), ("девушка, дочь старика", None), ("младший ученик", None), ("полный", None)):
            with self.subTest(note=note):
                self.assertEqual(noted_gender(note), woman)
        use = GenderUse(["Ли Мэй", "Ли Мин"], {"Ли Мэй": True, "Ли Мин": False})
        for place, text in enumerate(["Ли Мэй ушёл.", "Ли Мэй вошёл.", "Ли Мин ушёл."]):
            use.read(text, place)
        first, second = use.doubts()
        self.assertEqual((first.place, second.place), (0, 1))
        self.assertIn("в мужском роде («ушёл»), а пояснение в глоссарии требует женского.", str(first))

    def test_the_row_leads_to_the_paragraph(self):
        lines = {f"李梅走了{'一二三四五六七'[index]}步。": text for index, text in enumerate([*WOMAN, "Ли Мэй ушёл."])}
        row, = self.rows(lines, {"李梅": "Ли Мэй"})
        self.assertEqual((row["block"], row["attention"], row["remark"]), (5, True, "Ли Мэй — женщина."))
        self.assertIn("«Ли Мэй» здесь сказано в мужском роде («ушёл»), а в книге обычно в женском: 4 из 5.", row["reason"])
        self.assertEqual(row["translation_excerpt"], "Ли Мэй ушёл.")
        self.assertTrue(row["message"].endswith("Проверьте, о ком речь. · Ли Мэй ушёл. · " + list(lines)[4]))
        rows = self.rows(lines, {"李梅": {"ru": "Ли Мэй", "note": "юноша"}})
        self.assertEqual([(row["block"], row["remark"]) for row in rows], [(block, "Ли Мэй — мужчина.") for block in (1, 2, 3, 4)])

    def test_a_character_with_many_slips_is_better_described_to_the_model(self):
        lines = {f"李梅走了{'一二三四五六七八'[index]}步。": text for index, text in enumerate([*WOMAN, "Ли Мэй ушёл.", "Ли Мэй вздохнул.", "Ли Мэй молчал."])}
        self.assertEqual(len(self.rows(lines, {"李梅": "Ли Мэй"})), 3)
        self.assertIn("в нескольких местах: Ли Мэй — женщина. Напишите пол в поле note глоссария", self.output)
        self.rows(lines, {"李梅": {"ru": "Ли Мэй", "note": "девушка"}})
        self.assertNotIn("gender_advice", self.output)

    def rows(self, lines, glossary):
        class Backend:
            usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                return {"translations": [{"id": block["id"], "text": lines[block["text"]]} for block in json.loads(data)["blocks"]]}

        with TemporaryDirectory() as directory:
            book, terms = Path(directory, "book.txt"), Path(directory, "terms.json")
            book.write_text("\n".join(lines), encoding="utf-8")
            terms.write_text(json.dumps(glossary), encoding="utf-8")
            output = io.StringIO()
            with patch.object(pipeline, "provider_backend", lambda *_: Backend()), \
                    redirect_stdout(output), redirect_stderr(io.StringIO()):
                self.assertEqual(cli(["translate", "--no-auto-glossary", "--proofreading", "--json-events",
                                      "--glossary", str(terms), str(book)]) or 0, 0, output.getvalue()[-900:])
        self.output = output.getvalue()
        return [event for event in map(json.loads, output.getvalue().splitlines()) if event.get("status") == "gender_changes"]
