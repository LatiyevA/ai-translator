"""--leave-failed: a paragraph that cannot be translated stays in Chinese and the book is finished."""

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
from ai_translator.provider import ProviderRefusal, Usage

LINES = {
    "雨停了。": "Дождь кончился.", "风也停了。": "И ветер стих.", "他说了坏话。": "Он сказал грубость.",
    "她没有回头。": "Она не обернулась.", "天慢慢亮了。": "Понемногу рассвело.",
}
BAD = "他说了坏话。"


class Backend:
    """Refuses, or answers wrongly, whenever the bad paragraph is among the blocks."""

    def __init__(self, refuse=True, bad=(BAD,)):
        self.usage, self.refuse, self.bad = Usage(), refuse, set(bad)
        self.requests = []

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        self.requests.append(payload)
        texts = [block["text"] for block in payload["blocks"]]
        if self.bad & set(texts):
            if self.refuse:
                raise ProviderRefusal("Провайдер отклонил запрос.")
            return {"translations": [{"id": block["id"], "text": block["text"]} for block in payload["blocks"]]}
        suffix = " Да." if "draft" in payload else ""
        return {"translations": [{"id": number, "text": LINES.get(text, "Прошёл ещё один день.") + suffix}
                                 for number, text in enumerate(texts, 1)]}


class LeaveFailedTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.book = Path(temporary.name).resolve() / "book.txt"
        self.book.write_text("\n\n".join(LINES) + "\n", encoding="utf-8")

    def run_book(self, backend, *arguments, command="translate"):
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: backend), \
                redirect_stdout(output), redirect_stderr(errors):
            extra = () if command == "inspect" else ("--force",)
            status = cli([command, "--no-auto-glossary", *extra, *arguments, str(self.book)])
        return status, output.getvalue() + errors.getvalue()

    def result(self):
        return self.book.with_suffix(".ru.txt").read_text(encoding="utf-8").split("\n\n")

    def test_the_run_stops_by_default_and_names_the_option(self):
        for refuse in (True, False):
            with self.subTest(refuse=refuse):
                status, text = self.run_book(Backend(refuse))
                self.assertEqual(status, 1)
                self.assertIn("--leave-failed", text)
                status, text = self.run_book(Backend(refuse), "--json-events")
                self.assertEqual(json.loads(text.splitlines()[-1])["option"], "--leave-failed")

    def test_a_fixed_paragraph_is_no_longer_named_as_left_in_chinese(self):
        doubts = self.book.with_name("doubts.txt")
        backend = Backend()
        report = ("--leave-failed", "--proofreading", "--save-doubts", str(doubts))
        self.assertEqual(self.run_book(backend, *report)[0], 0)
        self.assertIn(f"{BAD} => Переведи абзац на русский.", doubts.read_text(encoding="utf-8"))
        backend.bad = set()
        status, text = self.run_book(backend, "--leave-failed", "--fix-file", str(doubts))
        self.assertEqual(status, 0, text)
        doubts.unlink()
        status, text = self.run_book(backend, *report)
        self.assertEqual((status, doubts.exists()), (0, False), text)
        self.assertNotIn("оставшихся на китайском", text)
        self.assertEqual(self.result()[2].strip(), LINES[BAD] + " Да.")

    def test_only_the_paragraph_that_fails_stays_in_chinese(self):
        for refuse in (True, False):
            with self.subTest(refuse=refuse):
                self.book.with_name("cache.sqlite3").unlink(missing_ok=True)
                state = ("--state", str(self.book.with_name("cache.sqlite3")))
                backend = Backend(refuse)
                status, text = self.run_book(backend, "--leave-failed", *state)
                self.assertEqual(status, 0, text)
                expected = [BAD if source == BAD else target for source, target in LINES.items()]
                self.assertEqual([part.strip() for part in self.result()], expected)
                self.assertIn(f"Абзацев, оставшихся на китайском: 1. «{BAD}».", text)
                self.assertNotIn(BAD, "".join(payload["preceding"] for payload in backend.requests))
                # The outcome is stored: nothing is asked again, and inspect sees a complete cache.
                again = Backend(refuse)
                self.assertEqual(self.run_book(again, "--leave-failed", "--max-calls", "0", *state)[0], 0)
                self.assertEqual(again.requests, [])
                self.assertIn('"complete": true', self.run_book(again, "--leave-failed", "--json-events", *state,
                                                                command="inspect")[1])
                # Without the option the paragraph is tried again, and only that paragraph.
                healed = Backend(bad=())
                self.assertEqual(self.run_book(healed, *state)[0], 0)
                self.assertEqual([[block["text"] for block in payload["blocks"]] for payload in healed.requests], [[BAD]])
                self.assertEqual([part.strip() for part in self.result()], list(LINES.values()))

    def test_a_batch_with_chinese_in_it_is_not_edited(self):
        backend = Backend()
        status, text = self.run_book(backend, "--leave-failed", "--edit")
        self.assertEqual(status, 0, text)
        self.assertFalse([payload for payload in backend.requests if "draft" in payload])
        self.assertNotIn("--retry-kept-drafts", text)

    def test_the_proofreading_report_has_the_address(self):
        status, text = self.run_book(Backend(), "--leave-failed", "--proofreading", "--json-events")
        items = [event for event in map(json.loads, text.splitlines()) if event["event"] == "proofreading_item"
                 and event["status"] == "left_untranslated"]
        self.assertEqual([(item["block"], item["original_excerpt"]) for item in items], [(3, BAD)])

    def test_a_model_that_translates_nothing_stops_and_goes_on_from_there(self):
        lines = [f"第{number}天过去了。" for number in "一二三四五六七八九"] + [f"又过了{number}天。" for number in "三四五六七八"]
        self.book.write_text("\n\n".join(lines) + "\n", encoding="utf-8")
        status, text = self.run_book(Backend(bad=lines), "--leave-failed")
        self.assertEqual(status, 1)
        self.assertIn("Не удалось перевести 10 абзацев подряд", text)
        self.assertNotIn("--leave-failed", text)
        status, text = self.run_book(Backend(bad=lines), "--leave-failed")
        self.assertEqual(status, 0, text)
        self.assertIn("оставшихся на китайском: 15", text)
        self.assertIn("и ещё 5", text)


if __name__ == "__main__":
    from unittest import main
    main()
