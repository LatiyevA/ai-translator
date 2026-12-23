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
from ai_translator.gender import GenderUse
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
                                     "— Нет, — сказал Ли Мэй отец.", "Ли Мэй, стол накрыт.", "Ли Мэйлин сказал."), [])

    def test_few_mentions_or_an_even_split_settle_nothing(self):
        self.assertEqual(self.doubts("Ли Мэй ушла.", "Ли Мэй пришла.", "Ли Мэй сказал."), [])
        self.assertEqual(self.doubts("Ли Мэй ушла.", "Ли Мэй пришла.", "Ли Мэй ушёл.", "Ли Мэй пришёл."), [])
        self.assertEqual(self.doubts(*WOMAN, "Ли Мэй ушёл.", names=("гора", "ли Мэй")), [])

    def test_the_row_leads_to_the_paragraph(self):
        lines = {f"李梅走了{'一二三四五六七'[index]}步。": text for index, text in enumerate([*WOMAN, "Ли Мэй ушёл."])}

        class Backend:
            usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                return {"translations": [{"id": block["id"], "text": lines[block["text"]]} for block in json.loads(data)["blocks"]]}

        with TemporaryDirectory() as directory:
            book, terms = Path(directory, "book.txt"), Path(directory, "terms.json")
            book.write_text("\n".join(lines), encoding="utf-8")
            terms.write_text('{"李梅": "Ли Мэй"}', encoding="utf-8")
            output = io.StringIO()
            with patch.object(pipeline, "provider_backend", lambda *_: Backend()), \
                    redirect_stdout(output), redirect_stderr(io.StringIO()):
                self.assertEqual(cli(["translate", "--no-auto-glossary", "--proofreading", "--json-events",
                                      "--glossary", str(terms), str(book)]) or 0, 0, output.getvalue()[-900:])
        row, = (event for event in map(json.loads, output.getvalue().splitlines()) if event.get("status") == "gender_changes")
        self.assertEqual((row["block"], row["attention"], row["remark"]), (5, True, "Ли Мэй — женщина."))
        self.assertIn("«Ли Мэй» здесь сказано в мужском роде («ушёл»), а в книге обычно в женском: 4 из 5.", row["reason"])
