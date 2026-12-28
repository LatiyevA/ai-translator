"""Round 433: a translation made by anyone is checked against its original without a model."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator import ebook
from ai_translator.checking import Paragraph, matched, pair_up, read_paragraphs
from ai_translator.cli import main as cli
from ai_translator.mcp_server import ServerError, Translator

ORIGINAL = ["《雪夜》", "第一章 雪", "他推开了门，外面下着大雪，院子里一个人也没有。", "“谁？”他问道。", "他三十多岁，身材很高。", "第二章 夜", "她左手拿着一盏灯，慢慢走下楼来。", "屋里很冷。", "两个人谁也没有说话，只听见风在窗外呼呼地吹。"]
RIGHT = ["«Снежная ночь»", "Глава 1. Снег", "Он распахнул дверь: снаружи валил густой снег, и во дворе не было ни души.", "— Кто там? — спросил он.", "Ему было за тридцать, и роста он был высокого.",
         "Глава вторая. Ночь", "Она держала лампу в левой руке и медленно спускалась по лестнице.", "В доме было холодно.", "Оба молчали, и только слышно было, как ветер воет за окном."]


class CheckTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.original, self.translation = self.folder / "книга.txt", self.folder / "перевод.txt"

    def check(self, translation, *arguments, code=0, original=ORIGINAL):
        self.original.write_text("\n".join(original), encoding="utf-8")
        self.translation.write_text("\n".join(translation), encoding="utf-8")
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["check", str(self.original), str(self.translation), *map(str, arguments)]) or 0, code, output.getvalue())
        return output.getvalue()

    def events(self, translation):
        events = [json.loads(line) for line in self.check(translation, "--json-events").splitlines()]
        return [event for event in events if event["event"] == "check_item"], events[-1]

    def test_a_good_translation_has_nothing_to_show(self):
        items, summary = self.events(RIGHT)
        self.assertEqual((items, summary["doubts"], summary["matched"]), ([], 0, 1.0))

    def test_mistakes_and_lost_paragraphs_are_named_with_their_places(self):
        wrong = [line.replace("в левой руке", "в правой руке").replace("за тридцать", "за сорок") for line in RIGHT]
        wrong.remove(RIGHT[2])
        items, summary = self.events(wrong)
        self.assertEqual([(item["chapter"], item["status"]) for item in items], [
            ("Глава 1. Снег", "not_translated"), ("Глава 1. Снег", "number_changed"), ("Глава вторая. Ночь", "meaning_changed")])
        self.assertEqual(items[2]["original"], ORIGINAL[6])
        self.assertEqual(summary["kinds"], {"not_translated": 1, "number_changed": 1, "meaning_changed": 1})

    def test_two_paragraphs_for_one_stay_together(self):
        divided = [*RIGHT[:2], "Он распахнул дверь.", "Снаружи валил густой снег, и во дворе не было ни души.", *RIGHT[3:]]
        self.assertEqual(self.events(divided)[0], [])
        pairs = pair_up([Paragraph(line) for line in ORIGINAL[2:5]], [Paragraph(line) for line in divided[2:6]])
        self.assertEqual([pair.source for pair in pairs], ORIGINAL[2:5])
        self.assertEqual(matched(pairs), 1.0)

    def test_the_list_goes_to_a_file(self):
        target = self.folder / "места.txt"
        printed = self.check([line.replace("левой", "правой") for line in RIGHT], "-o", target)
        self.assertIn("Стоит проверить мест: 1 (смысл изменился 1).", printed)
        self.assertNotIn("правой руке", printed)
        self.assertIn("Глава вторая. Ночь · абзац 7\n    В оригинале 左手, а в переводе «правой руке».", target.read_text(encoding="utf-8"))
        self.assertIn("уже существует", self.check(RIGHT, "-o", target, code=1))

    def test_what_does_not_fit_is_said(self):
        self.assertIn("нет китайского текста", self.check(RIGHT, code=1, original=RIGHT))
        self.assertIn("нет русского текста", self.check(ORIGINAL, code=1))
        self.assertIn("похоже, это другая книга", self.check(["Глава 1. Снег", "Конец."]))

    def test_books_of_any_format(self):
        moment = datetime(2026, 1, 2, tzinfo=timezone.utc)
        for lines, stem in ((ORIGINAL, "zh"), (RIGHT, "ru")):
            book = ebook.Novel(lines[0], "", [ebook.Section(lines[1], 1, lines[2:5]), ebook.Section(lines[5], 1, lines[6:])], moment)
            for suffix in (".epub", ".fb2", ".fb2.zip"):
                path = self.folder / (stem + suffix)
                ebook.writer(path, lambda name, book=book: book)(path)
                found = read_paragraphs(path)
                self.assertEqual([item.text.replace("\u00a0", " ") for item in found], lines[1:])
                self.assertEqual([item.opens for item in found if item.opens is not None], [1, 2])

    def test_an_agent_asks_for_the_same(self):
        self.check([line.replace("левой", "правой") for line in RIGHT])
        original, translation = str(self.original.resolve()), str(self.translation.resolve())
        result = Translator().check_translation(original, translation)
        self.assertEqual((result["items_total"], result["items"][0]["chapter"], result["matched"]), (1, "Глава вторая. Ночь", 1.0))
        self.assertIn("Стоит проверить мест: 1", result["summary"])
        self.assertEqual(Translator().check_translation(original, translation, since=1)["items"], [])
        with self.assertRaisesRegex(ServerError, "Первым укажите оригинал"):
            Translator().check_translation(translation, original)
