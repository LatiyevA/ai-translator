"""A batch whose translation fails twice is translated in halves instead of stopping the book."""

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
from ai_translator.provider import AnswerTooLong, InvalidStructuredOutput, ProviderRefusal, Usage

LINES = {"他走进了房间。": "Он вошёл в комнату.", "外面下着大雨。": "Снаружи лил дождь.",
         "她没有说话。": "Она промолчала.", "灯忽然灭了。": "Вдруг погас свет.", "门开了。": "Дверь открылась."}


class Backend:
    def __init__(self, timeout, *, most=99, broken="", refused="", edits=True, cut=InvalidStructuredOutput):
        self.usage = Usage()
        self.most, self.broken, self.refused, self.edits = most, broken, refused, edits
        self.cut = cut
        self.asked: list[tuple[str, int]] = []
        self.payloads: list[dict] = []

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        blocks = payload["blocks"]
        texts = [block["text"] for block in blocks]
        if "entries" in schema["properties"]:
            return {"entries": []}
        self.asked.append(("edit" if "draft" in payload else "translate", len(blocks)))
        self.payloads.append(payload)
        if self.refused in texts:
            raise ProviderRefusal("Провайдер отказался.")
        if len(blocks) > self.most and "draft" not in payload:
            raise self.cut("Ответ обрезан.")
        if "draft" in payload and not self.edits:
            raise self.cut("Ответ обрезан.")
        return {"translations": [{"id": block["id"], "text": block["text"] if block["text"] == self.broken
                                  else LINES[block["text"]]} for block in blocks]}


class SplitBatchTests(TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.book = Path(self.folder.name, "book.txt")
        self.book.write_text("\n".join(LINES) + "\n", encoding="utf-8")
        self.output = Path(self.folder.name, "book.ru.txt")

    def run_cli(self, backend, *arguments, command="translate"):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: backend), \
                redirect_stdout(out), redirect_stderr(err):
            status = cli([command, "--no-auto-glossary", *arguments, str(self.book)])
        return status, out.getvalue() + err.getvalue()

    def test_a_batch_that_fails_as_a_whole_is_finished_in_parts(self):
        backend = Backend(0, most=2)
        status, text = self.run_cli(backend)
        self.assertEqual(status, 0, text)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "\n".join(LINES.values()) + "\n")
        # Twice whole, twice the first three blocks, then the parts that pass.
        self.assertEqual(backend.asked, [("translate", size) for size in (5, 5, 3, 3, 2, 1, 2)])
        # Each part reads what surrounds it: the translation before it and the original after it.
        last = backend.payloads[-1]
        self.assertTrue(last["preceding"].endswith("Она промолчала."), last["preceding"])
        self.assertEqual(backend.payloads[4]["following"], "她没有说话。 灯忽然灭了。 门开了。")

    def test_the_outcome_is_reused(self):
        self.run_cli(Backend(0, most=2))
        status, text = self.run_cli(repeat := Backend(0, most=2), "--force")
        self.assertEqual((status, repeat.asked), (0, []), text)
        status, text = self.run_cli(Backend(0), command="inspect")
        self.assertIn("Всё уже переведено: новых запросов не будет", text)

    def test_editing_still_reads_the_whole_batch(self):
        backend = Backend(0, most=2)
        self.assertEqual(self.run_cli(backend, "--edit")[0], 0)
        self.assertEqual(backend.asked[-1], ("edit", 5))
        # A request to edit again leaves the finished translation of the parts alone.
        retry = Backend(0, most=2)
        self.assertEqual(self.run_cli(retry, "--edit", "--retry-kept-drafts", "--force")[0], 0)
        self.assertEqual(retry.asked, [])

    def test_the_paragraph_that_cannot_be_translated_is_named(self):
        backend = Backend(0, broken="外面下着大雨。")
        status, text = self.run_cli(backend)
        self.assertEqual(status, 1)
        self.assertIn("Абзац: «外面下着大雨。».", text)
        self.assertIn("Пакет 1 из 1", text)
        self.assertFalse(self.output.exists())
        # The failed paragraph alone is asked again on the next run.
        self.run_cli(repeat := Backend(0, broken="外面下着大雨。"))
        self.assertEqual(repeat.asked, [("translate", 1)] * 2)

    def test_a_refusal_by_the_provider_is_not_worked_around(self):
        backend = Backend(0, refused="灯忽然灭了。")
        status, text = self.run_cli(backend)
        self.assertEqual((status, backend.asked), (1, [("translate", 5)]))
        self.assertIn("Провайдер отказался", text)

    def test_the_request_limit_still_stops_the_run(self):
        backend = Backend(0, most=2)
        self.assertEqual(self.run_cli(backend, "--max-calls", "3")[0], 3)
        self.assertEqual(len(backend.asked), 3)
        rest = Backend(0, most=2)
        self.assertEqual(self.run_cli(rest)[0], 0)
        self.assertEqual(rest.asked, [("translate", size) for size in (3, 2, 1, 2)])

    def test_proofreading_tells_about_the_parts(self):
        status, text = self.run_cli(Backend(0, most=2), "--proofreading")
        self.assertEqual(status, 0)
        self.assertIn("Блоки 1–5 пакета переведены по частям", text)

    def test_one_translation_for_two_paragraphs_is_left_to_proofreading(self):
        same = "Он вошёл в комнату и увидел на столе письмо."
        first, second = "他走进房间，看见桌上放着一封信。", "她离开学校，忘记带走自己的雨伞。"
        self.book.write_text(f"{first}\n{second}\n", encoding="utf-8")
        with patch.dict(LINES, {first: same, second: same}):
            status, text = self.run_cli(Backend(0), "--proofreading")
        self.assertEqual(status, 0, text)
        self.assertIn("не проходит общую проверку: Блоки 1 и 2 получили одинаковый перевод", text)

    def test_an_answer_cut_at_the_length_limit_is_not_paid_for_twice(self):
        backend = Backend(0, most=2, cut=AnswerTooLong)
        self.assertEqual(self.run_cli(backend)[0], 0)
        self.assertEqual(backend.asked, [("translate", size) for size in (5, 3, 2, 1, 2)])
        self.assertEqual(self.run_cli(repeat := Backend(0, most=2, cut=AnswerTooLong), "--force")[0], 0)
        self.assertEqual(repeat.asked, [])

    def test_an_edit_that_is_too_long_keeps_the_draft(self):
        backend = Backend(0, edits=False, cut=AnswerTooLong)
        status, text = self.run_cli(backend, "--edit")
        self.assertEqual((status, backend.asked), (0, [("translate", 5), ("edit", 5)]), text)
        self.assertIn("сохранён черновой перевод", text)

    def test_one_paragraph_that_is_too_long_names_the_setting_and_the_place(self):
        status, text = self.run_cli(Backend(0, most=0, cut=AnswerTooLong))
        self.assertEqual(status, 1)
        self.assertIn("Абзац: «他走进了房间。».", text)
        self.assertIn("Пакет 1 из 1", text)
