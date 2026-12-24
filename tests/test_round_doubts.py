"""Round 155: the proofreading report points at speech and questions that the translation has lost."""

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
from ai_translator.pipeline import Piece, _doubts, _translations, said_nearby
from ai_translator.proofreading import Proofreading
from ai_translator.provider import Usage


class DoubtTests(TestCase):
    def test_lost_speech_and_questions(self):
        for source, translation, count in (
            ("“走吧。”", "Идём.", 1), ("他说：“走吧。”", "Он позвал её с собой.", 1), ("“你去吗？”", "Ты пойдёшь.", 2),
            ("你去吗？", "Ты, наверное, пойдёшь.", 1),
        ):
            with self.subTest(source=source):
                self.assertEqual(len(list(_doubts(source, translation))), count)

    def test_a_faithful_translation_is_not_mentioned(self):
        for source, translation in (
            ("“走吧。”", "— Идём."), ("“走吧。”", "«Идём»."), ("“走吧。”", "- Идём."), ("他说：“你去吗？”", "— Ты пойдёшь? — спросил он."),
            ("你去吗？", "Пойдёшь?!"), ("他读过《雪夜》。", "Он читал «Снежную ночь»."), ("所谓“英雄”，不过如此。", "Таковы они, так называемые герои."),
            ("他问：“真的吗？”", "Он спросил, правда ли это."), ("难道他不知道吗？", "Неужели он не знал!"), ("他该怎么办才好？", "Он не знал, как быть."), ("谁知道呢？", "Кто его знает."),
            ("他心想：“糟了。”", "Плохо дело, подумал он."),
        ):
            with self.subTest(source=source):
                self.assertEqual(list(_doubts(source, translation)), [])

    def test_the_text_of_another_paragraph(self):
        source, translation = "李梅推开门，风雪扑面而来。", "Ли Мэй распахнула дверь, и метель ударила ей в лицо. Было холодно."
        for other, text, found in (
            ("张伟坐在火炉旁边。", "Он сидел. Ли Мэй распахнула дверь — и метель ударила ей в лицо!", True), ("李梅推开门，又关上。", translation, False),
            (source, translation, False), ("张伟坐在火炉旁边。", "Было холодно.", False), ("甲", translation, True), ("……", "Чжан Вэй грелся у очага.", False),
        ):
            with self.subTest(other=other, text=text):
                self.assertEqual(said_nearby(other, text, source, translation) is not None, found)
        rows = []
        report = Proofreading(rows.append)
        units = [Unit(text, lambda text: None) for text in (source, "张伟坐在火炉旁边。")]
        report.misplaced([Piece(unit, unit.source, True, True, 0, 0, address=(1, number, 1)) for number, unit in enumerate(units, 1)],
                         [unit.source for unit in units], [translation, translation])
        self.assertEqual([(row["block"], row["status"], row["attention"], row["translation_excerpt"]) for row in rows],
                         [(2, "unverified", True, "Ли Мэй распахнула дверь, и метель ударила ей в лицо")])

    def test_a_text_that_breaks_off(self):
        source = "他在门口站了很久，然后走了。"
        for translation, count in (
            ("Он долго стоял у двери, а потом", 1), ("Он долго стоял у двери,", 1), ("Он долго стоял у двери, а⟦A1⟧", 1), ("Он долго стоял у двери, а потом ушёл.", 0),
            ("Он долго стоял у двери, «а потом ушёл…»", 0), ("Он «долго стоял у двери, а потом ушёл.", 1), ("Он «долго» стоял у двери, а потом ушёл.", 0),
        ):
            with self.subTest(translation):
                self.assertEqual(len(list(_doubts(source, translation))), count)
        # A title has no full stop in the original either, and a speech of several paragraphs is closed in the last one.
        self.assertEqual(list(_doubts("第一章　风雪夜归人的故事", "Глава 1. О том, кто вернулся")), [])
        self.assertEqual(list(_doubts("“他在门口站了很久，然后走了。", "«Он долго стоял у двери и ушёл.")), [])

    def test_a_polite_address_that_became_familiar(self):
        for source, translation, count in (
            ("“您请坐。”", "— Садись, это твоё место.", 1), ("“我敬您一杯！”", "— Пью за Тебя!", 1), ("“您请坐。”", "— Садитесь, прошу вас.", 0),
            ("“您请坐。”", "— Прошу, господин.", 0), ("“你坐，我给您倒茶。”", "— Садись, я налью тебе чаю.", 0), ("“你请坐。”", "— Садись, твоё место.", 0),
            ("“您的东西。”", "— Творите что хотите.", 0),
        ):
            with self.subTest(translation):
                self.assertEqual(len(list(_doubts(source, translation))), count)

    def test_one_person_is_addressed_in_two_ways(self):
        for source, translation, count in (
            ("“你坐，你的茶凉了。”", "— Садитесь, ваш чай остыл, а ты молчишь.", 1), ("“你坐，你的茶凉了。”", "— Садись, твой чай остыл.", 0),
            ("“你们坐，你别走。”", "— Садитесь, вам нальют, а ты не уходи.", 0), ("“你走。”“你呢？”", "— Ты иди. — А вы?", 0),
            ("“你和他都走吧。”", "— Вы оба идите, и ты тоже.", 0),
        ):
            with self.subTest(translation):
                self.assertEqual(len(list(_doubts(source, translation))), count)

    def test_a_phrase_said_twice_in_a_row(self):
        twice = "Он долго стоял у двери. Он долго стоял у двери! Потом ушёл."
        self.assertEqual(list(_doubts("他在门口站了很久，然后走了。", twice)),
                         ["В переводе дважды подряд одна и та же фраза: «Он долго стоял у двери». В оригинале повтора нет."])
        for source, translation in (("他在门口站了很久。他在门口站了很久。", twice), ("快跑，快跑，他喊。", twice), ("他走了。", "Нет. Нет. Он ушёл."),
                                    ("他站了很久，又站了很久。", "Он долго стоял у двери. Ветер. Он долго стоял у двери.")):
            with self.subTest(source=source):
                self.assertEqual(list(_doubts(source, translation)), [])

    def test_the_note_is_made_only_for_the_report(self):
        unit = Unit("“走吧。”", lambda text: None)
        response = {"translations": [{"id": 1, "text": "Идём."}]}
        for wanted in (True, False):
            notes = []
            _translations(response, [Piece(unit, unit.source, True, True, 0, 0)], notes=notes, check_numbers=wanted)
            self.assertEqual(len(notes), wanted)

    def test_the_report_has_every_reason(self):
        class Backend:
            usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                return {"translations": [{"id": block["id"], "text": "Ты, наверное, пойдёшь."}
                                         for block in json.loads(data)["blocks"]]}

        output = io.StringIO()
        with TemporaryDirectory() as folder, patch.object(pipeline, "provider_backend", lambda *_: Backend()), \
                redirect_stdout(output), redirect_stderr(io.StringIO()):
            book = Path(folder) / "book.txt"
            book.write_text("“你去吗？”\n", encoding="utf-8")
            self.assertEqual(cli(["translate", "--no-auto-glossary", "--proofreading", "--json-events", str(book)]) or 0, 0)
        reasons = [row["reason"] for row in map(json.loads, output.getvalue().splitlines()) if row["event"] == "proofreading_item"]
        self.assertEqual([reason.split()[0] for reason in reasons], ["В", "Оригинал"])
