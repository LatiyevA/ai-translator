"""Round 21: glossary aliases count as one name, near-identical paragraphs may share a translation, rough tens."""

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
from ai_translator.numerals import numeric_verdict
from ai_translator.pipeline import InvalidAnswer, Piece, _translations
from ai_translator.provider import Usage

HERMIONE = {"ru": "Гермиона", "forms": ["Гермионы", "Гермионе", "Гермиону", "Гермионой"]}
STRICT = {"赫敏": HERMIONE, "妙丽": HERMIONE}


def piece(text: str) -> Piece:
    return Piece(Unit(text, lambda value: None), text, True, True, 0, 0)


def answer(*texts: str) -> dict:
    return {"translations": [{"id": index, "text": text} for index, text in enumerate(texts, 1)]}


class AliasTests(TestCase):
    def test_one_mention_of_the_name_covers_both_spellings_of_the_entry(self):
        texts = ["Гермиона толкнула дверь.", "Она улыбнулась."]
        self.assertEqual(_translations(answer(*texts), [piece("赫敏推开门。"), piece("妙丽笑了。")],
                                       {"赫敏": "Гермиона", "妙丽": "Гермиона"}, STRICT), texts)

    def test_the_name_is_still_required_somewhere_in_the_batch(self):
        with self.assertRaisesRegex(InvalidAnswer, "Гермиона"):
            _translations(answer("Она толкнула дверь.", "Она улыбнулась."), [piece("赫敏推开门。"), piece("妙丽笑了。")],
                          {"赫敏": "Гермиона", "妙丽": "Гермиона"}, STRICT)

    def test_a_spelling_repeated_in_one_block_still_asks_for_the_name_there(self):
        with self.assertRaisesRegex(InvalidAnswer, "В блоке 1"):
            _translations(answer("Она сказала, что она вернётся.", "Гермиона ушла."),
                          [piece("妙丽说，妙丽会回来。"), piece("赫敏走了。")],
                          {"赫敏": "Гермиона", "妙丽": "Гермиона"}, STRICT)


class SameTranslationTests(TestCase):
    def test_paragraphs_that_differ_by_an_alias_may_share_a_translation(self):
        same = "Гермиона кивнула и ничего не сказала."
        glossary = {"赫敏": "Гермиона", "妙丽": "Гермиона"}
        self.assertEqual(_translations(answer(same, same), [piece("赫敏点了点头，没有说话。"), piece("妙丽点了点头，没有说话。")],
                                       glossary), [same, same])

    def test_paragraphs_that_differ_by_a_particle_may_share_a_translation(self):
        same = "Он тихо кивнул и ничего не сказал."
        self.assertEqual(_translations(answer(same, same), [piece("他轻轻地点了点头，什么也没说。"),
                                                            piece("他轻轻点了点头，什么也没说。")]), [same, same])

    def test_different_names_still_need_different_translations(self):
        same = "Гермиона кивнула и ничего не сказала."
        with self.assertRaisesRegex(InvalidAnswer, "одинаковый перевод"):
            _translations(answer(same, same), [piece("赫敏点了点头，没有说话。"), piece("罗恩点了点头，没有说话。")],
                          {"赫敏": "Гермиона", "罗恩": "Рон"})

    def test_an_aspect_marker_is_not_a_particle(self):
        same = "Он больше не учится в этой школе, теперь он работает."
        with self.assertRaisesRegex(InvalidAnswer, "одинаковый перевод"):
            _translations(answer(same, same), [piece("他现在不是那个学校的学生了。"), piece("他现在不是那个学校的学生。")])

    def test_a_negation_is_not_a_particle(self):
        same = "Он сегодня придёт в школу на занятия."
        with self.assertRaisesRegex(InvalidAnswer, "одинаковый перевод"):
            _translations(answer(same, same), [piece("他今天会来学校上课了。"), piece("他今天不会来学校上课了。")])


class RoughTensTests(TestCase):
    def test_neighbouring_digits_before_a_unit_are_a_range(self):
        for source, target in (("七八十", "70–80"), ("三四十", "30-40"), ("两三百", "200–300"),
                               ("五六千", "5000 или 6000"), ("十七八", "17–18"), ("七八亿", "700000000–800000000")):
            with self.subTest(source=source):
                self.assertIs(numeric_verdict(source, target), True)

    def test_a_rough_amount_read_as_one_number_is_left_for_proofreading(self):
        for source, target in (("七八十", "78"), ("七八十", "780"), ("七八十", "70")):
            with self.subTest(source=source, target=target):
                self.assertIsNone(numeric_verdict(source, target))

    def test_real_numbers_with_units_keep_their_check(self):
        self.assertIs(numeric_verdict("七十八", "78"), True)
        self.assertIs(numeric_verdict("七十八", "70–80"), False)


class SplitGlossary:
    """Gives two renderings of one name in every batch that holds it, which no correction repairs."""
    asked: list[str] = []

    def __init__(self, timeout):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        blocks = json.loads(data)["blocks"]
        if "entries" in schema["properties"]:
            self.asked.append(blocks[0]["text"])
            if any("哈利" in block["text"] for block in blocks):
                return {"entries": [{"zh": "哈利", "ru": "Гарри"}, {"zh": "哈利", "ru": "Харри"}]}
            return {"entries": [{"zh": "赫敏", "ru": "Гермиона"}]}
        return {"translations": [{"id": block["id"], "text": "Гермиона улыбнулась."} for block in blocks]}


class GlossaryBatchTests(TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.book = Path(self.folder.name) / "book.txt"
        # What happens to one batch; tests/test_round_glossary_together.py has several in one request.
        self.enterContext(patch.object(pipeline, "GLOSSARY_BATCHES", 1))
        SplitGlossary.asked = []

    def run_command(self, *lines, arguments=("translate",)):
        # A paragraph this long fills a batch of its own.
        self.book.write_text("\n".join(line + "。" * 390 for line in lines) + "\n", encoding="utf-8")
        config = Path(self.folder.name) / "config.toml"
        config.write_text("batch_chars = 400\n", encoding="utf-8")
        stderr = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: SplitGlossary(timeout)), \
                redirect_stdout(io.StringIO()), redirect_stderr(stderr):
            status = cli([*arguments, "--config", str(config), "--force", str(self.book)])
        return status, stderr.getvalue()

    def test_a_batch_without_terms_does_not_stop_the_translation(self):
        lines = ("哈利推开门", "赫敏笑了", "哈利坐下了", "赫敏站起来了")
        terms = Path(self.folder.name) / "terms.json"
        status, message = self.run_command(*lines, arguments=("translate", "--save-glossary", str(terms)))
        self.assertEqual(status, 0, message)
        self.assertEqual(message.count("Термины не собраны. Этап «глоссарий»: Для '哈利' указаны разные переводы"), 2)
        self.assertRegex(message, r"Пакет 1 из 4, начало: «哈利推开门")
        self.assertIn("вручную", message)
        self.assertEqual(json.loads(terms.read_text(encoding="utf-8")), {"赫敏": "Гермиона"})
        # The outcome is stored: a repeat asks for nothing.
        SplitGlossary.asked = []
        self.assertEqual(self.run_command(*lines)[0], 0)
        self.assertEqual(SplitGlossary.asked, [])

    def test_several_batches_in_a_row_stop_the_run_with_a_way_out(self):
        lines = [f"哈利{verb}了" for verb in "来走坐站笑哭"]
        status, message = self.run_command(*lines)
        self.assertEqual((status, len(SplitGlossary.asked)), (1, 6), message)
        self.assertIn("в 3 пакетах подряд", message)
        self.assertRegex(message, r"Пакет 3 из 6, начало: «")
        self.assertIn("без автоматического сбора терминов", message)
        # The next run asks the last of them once more, not all three.
        SplitGlossary.asked = []
        self.run_command(*lines)
        self.assertEqual(len(SplitGlossary.asked), 2)

    def test_the_glossary_command_suggests_only_adding_the_terms_by_hand(self):
        status, message = self.run_command("哈利来了", "哈利走了", "哈利笑了", arguments=("glossary",))
        self.assertEqual(status, 1)
        self.assertIn("вручную", message)
        self.assertNotIn("без автоматического сбора терминов", message)


class Recording:
    calls: list[str] = []
    TEXTS = {"第一章": "Глава первая", "第二章": "Глава вторая", "哈利推开门。": "Гарри толкнул дверь.",
             "赫敏笑了。": "Гермиона улыбнулась."}

    def __init__(self, timeout):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        if "entries" in schema["properties"]:
            Recording.calls.append("glossary")
            return {"entries": []}
        Recording.calls.append("translate")
        blocks = json.loads(data)["blocks"]
        return {"translations": [{"id": block["id"], "text": self.TEXTS[block["text"]]} for block in blocks]}


class ParallelGlossaryTests(TestCase):
    def check(self, *glossary_options):
        with TemporaryDirectory() as folder:
            book = Path(folder) / "book.txt"
            book.write_text("第一章\n哈利推开门。\n\n第二章\n赫敏笑了。\n", encoding="utf-8")
            config = Path(folder) / "config.toml"
            config.write_text("parallel = 2\n", encoding="utf-8")
            options = [option.replace("CONFIG", str(config)) for option in glossary_options]
            Recording.calls = []
            with patch.object(pipeline, "provider_backend", lambda name, timeout: Recording(timeout)), \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as stderr:
                status = cli(["glossary", *options, str(book), "-o", str(Path(folder) / "terms.json")])
                self.assertEqual(status, 0, stderr.getvalue())
                gathered = list(Recording.calls)
                Recording.calls = []
                status = cli(["translate", "--parallel", "2", str(book)])
                self.assertEqual(status, 0, stderr.getvalue())
        self.assertEqual(gathered, ["glossary"])
        # The translation splits the book by chapters too, so every glossary answer comes from the cache.
        self.assertEqual(Recording.calls, ["translate", "translate"])

    def test_the_glossary_command_splits_the_book_as_a_parallel_translation(self):
        self.check("--parallel", "2")

    def test_the_parallel_setting_in_the_configuration_splits_the_glossary_batches(self):
        self.check("--config", "CONFIG")
