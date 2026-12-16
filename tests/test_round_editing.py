"""Round 15: a batch whose editing fails keeps its draft, and the mixed review result keeps strict names."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator import seal
from ai_translator.cli import main as cli
from ai_translator.paths import default_output
from ai_translator.provider import Usage

BOOK = """<FictionBook>
  <description><title-info><book-title>Rain</book-title></title-info></description>
  <body><section><p>哈利开门。</p><p>哈利笑了。</p></section></body>
</FictionBook>"""


class Scripted:
    """Answers by stage; each test replaces the editing or review answer."""

    calls: list[tuple[str, dict]] = []
    edit = None
    review = None

    def __init__(self, timeout: int):
        self.usage = Usage()

    def check(self) -> None:
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        properties = schema["properties"]
        if "choices" in properties:
            stage = "review"
        elif "draft" in payload:
            stage = "edit"
        else:
            stage = "translate"
        self.calls.append((stage, payload))
        if stage == "review":
            return Scripted.review(payload)
        if stage == "edit" and Scripted.edit is not None:
            return Scripted.edit(payload)
        texts = {"哈利开门。": "Гарри открыл дверь.", "哈利笑了。": "Он улыбнулся."}
        prefix = "Тихо. " if stage == "edit" else ""
        return {"translations": [{"id": block["id"], "text": prefix + texts[block["text"]]}
                                 for block in payload["blocks"]]}


class Book(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {seal.KEY_FILE_ENV: str(self.directory / "key" / "cache-key")}))
        self.enterContext(patch("ai_translator.pipeline.Codex", Scripted))
        Scripted.calls = []
        Scripted.edit = None
        Scripted.review = None
        self.source = self.directory / "book.fb2"
        self.source.write_text(BOOK, encoding="utf-8")
        self.glossary = self.directory / "glossary.json"
        self.glossary.write_text(json.dumps({"哈利": {"ru": "Гарри", "forms": ["Гарри"]}}, ensure_ascii=False),
                                 encoding="utf-8")

    def invoke(self, *args, expected=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            status = cli(list(map(str, args)))
        self.assertEqual(status, expected, stderr.getvalue() or stdout.getvalue())
        return [json.loads(line) for line in stdout.getvalue().splitlines()]

    def translate(self, *extra, expected=0):
        return self.invoke("translate", "--json-events", "--edit", "--no-auto-glossary",
                           "--glossary", self.glossary, *extra, self.source, expected=expected)


class EditingFallbackTests(Book):

    def test_a_batch_whose_editing_fails_twice_keeps_its_draft_and_the_book_is_written(self):
        Scripted.edit = lambda payload: {"translations": []}
        events = self.translate("--proofreading")
        output = default_output(self.source, "translate").read_text(encoding="utf-8")
        self.assertIn("Гарри открыл дверь.", output)
        self.assertNotIn("Тихо.", output)
        kept = next(event for event in events if event["event"] == "kept_drafts")
        self.assertEqual(kept["batches"], 1)
        items = [event for event in events if event["event"] == "proofreading_item"]
        self.assertEqual([(item["stage"], item["status"]) for item in items], [("edit", "draft_kept")])
        self.assertEqual([stage for stage, _ in Scripted.calls], ["translate", "edit", "edit"])

    def test_a_kept_draft_is_reused_by_a_later_run_without_requests(self):
        Scripted.edit = lambda payload: {"translations": []}
        first = self.translate("--proofreading")
        published = default_output(self.source, "translate").read_bytes()
        calls = len(Scripted.calls)
        replay = self.translate("--proofreading", "--force", "--max-calls", "0")
        self.assertEqual(len(Scripted.calls), calls)
        self.assertEqual(default_output(self.source, "translate").read_bytes(), published)
        items = [(e["stage"], e["status"]) for e in replay if e["event"] == "proofreading_item"]
        self.assertEqual(items, [(e["stage"], e["status"]) for e in first if e["event"] == "proofreading_item"])
        inspection = self.invoke("inspect", "--json-events", "--edit", "--no-auto-glossary", "--glossary",
                                 self.glossary, self.source)
        self.assertTrue(next(e for e in inspection if e["event"] == "cache_replay")["complete"])

    def test_a_retry_that_sends_nothing_keeps_the_stored_outcome(self):
        Scripted.edit = lambda payload: {"translations": []}
        self.translate()
        calls = len(Scripted.calls)
        self.translate("--force", "--retry-kept-drafts", "--max-calls", "0", expected=3)
        self.translate("--force", "--max-calls", "0")
        self.assertEqual(len(Scripted.calls), calls)

    def test_retry_kept_drafts_asks_for_the_edit_again(self):
        Scripted.edit = lambda payload: {"translations": []}
        self.translate()
        inspection = self.invoke("inspect", "--json-events", "--edit", "--no-auto-glossary", "--glossary",
                                 self.glossary, "--retry-kept-drafts", self.source)
        replay = next(e for e in inspection if e["event"] == "cache_replay")
        self.assertEqual((replay["complete"], replay["first_missing_stage"]), (False, "edit"))
        Scripted.edit = None
        events = self.translate("--force", "--retry-kept-drafts")
        self.assertNotIn("kept_drafts", [event["event"] for event in events])
        self.assertIn("Тихо. Гарри", default_output(self.source, "translate").read_text(encoding="utf-8"))
        Scripted.edit = lambda payload: {"translations": []}
        calls = len(Scripted.calls)
        self.translate("--force", "--max-calls", "0")
        self.assertEqual(len(Scripted.calls), calls)

    def test_without_proofreading_the_report_says_how_to_find_the_batches(self):
        Scripted.edit = lambda payload: {"translations": []}
        events = self.translate()
        kept = next(event for event in events if event["event"] == "kept_drafts")
        self.assertIn("--proofreading", kept["message"])

    def test_a_failed_review_keeps_the_draft_and_drops_the_editing_notes(self):
        Scripted.review = lambda payload: {"choices": "не список"}
        events = self.translate("--review-edits", "--proofreading")
        output = default_output(self.source, "translate").read_text(encoding="utf-8")
        self.assertIn("Гарри открыл дверь.", output)
        self.assertNotIn("Тихо.", output)
        items = [event for event in events if event["event"] == "proofreading_item"]
        self.assertEqual([(item["stage"], item["status"]) for item in items], [("review", "draft_kept")])
        self.assertEqual(next(e for e in events if e["event"] == "proofreading")["checked"], 0)

    def test_versioned_sample_pairs_keep_the_draft_of_a_batch_that_kept_it(self):
        Scripted.edit = lambda payload: {"translations": []}
        events = self.invoke("sample", "--json-events", "--edit", "--no-auto-glossary", "--glossary", self.glossary,
                             "--sample-pairs", "--sample-versions", self.source)
        pairs = [event for event in events if event["event"] == "sample_pair"]
        self.assertEqual([(pair["draft"], pair["edited"]) for pair in pairs],
                         [("Гарри открыл дверь.", None), ("Он улыбнулся.", None)])

    def test_a_working_edit_reports_no_kept_drafts(self):
        events = self.translate()
        self.assertNotIn("kept_drafts", [event["event"] for event in events])
        self.assertIn("Тихо. Гарри", default_output(self.source, "translate").read_text(encoding="utf-8"))


class ReviewGlossaryTests(Book):
    def test_a_review_mix_that_loses_a_strict_name_is_sent_back(self):
        # The draft names Harry only in block 1 and the edit only in block 2, so each version alone keeps him.
        Scripted.edit = lambda payload: {"translations": [
            {"id": 1, "text": "Он открыл дверь."}, {"id": 2, "text": "Гарри улыбнулся."},
        ]}
        both = [{"id": 1, "version": "edited"}]
        answers = iter([{"choices": [*both, {"id": 2, "version": "draft"}]},
                        {"choices": [*both, {"id": 2, "version": "edited"}]}])
        Scripted.review = lambda payload: next(answers)
        self.translate("--review-edits")
        reviews = [payload for stage, payload in Scripted.calls if stage == "review"]
        self.assertEqual(len(reviews), 2)
        self.assertIn("Гарри", reviews[1]["rejected"])
        output = default_output(self.source, "translate").read_text(encoding="utf-8")
        self.assertIn("Гарри улыбнулся.", output)

    def test_a_review_answer_cached_before_the_check_is_asked_again(self):
        Scripted.edit = lambda payload: {"translations": [
            {"id": 1, "text": "Он открыл дверь."}, {"id": 2, "text": "Гарри улыбнулся."},
        ]}
        Scripted.review = lambda payload: {"choices": [{"id": 1, "version": "edited"}, {"id": 2, "version": "draft"}]}
        events = self.translate("--review-edits", "--proofreading")
        # Both answers lose the name, so the batch keeps its draft, which names Harry in block 1.
        self.assertEqual(next(e for e in events if e["event"] == "kept_drafts")["batches"], 1)
        self.assertIn("Гарри открыл дверь.", default_output(self.source, "translate").read_text(encoding="utf-8"))


try:
    from ai_translator.desktop import QApplication
    from ai_translator.desktop_dialogs import SamplePreview
    from ai_translator.pipeline import SamplePair
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_QT") == "1":
        raise
    QApplication = None


@skipIf(QApplication is None, "PySide6 не установлен")
class KeptDraftPreviewTests(TestCase):
    def test_a_kept_draft_is_not_counted_as_an_edit(self):
        QApplication.instance() or QApplication([])
        preview = SamplePreview()
        self.addCleanup(preview.deleteLater)
        pairs = [SamplePair("哈利开门。", "Гарри открыл дверь.", "Гарри открыл дверь.", None, None),
                 SamplePair("哈利笑了。", "Гарри улыбнулся.", "Он улыбнулся.", "Гарри улыбнулся.", None)]
        preview.set_pairs(Path("sample.txt"), pairs, versions_enabled=True)
        preview.change_filter.setCurrentIndex(preview.change_filter.findData("edit"))
        self.assertEqual(preview.matches, [2])
