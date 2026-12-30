"""Round 243: a sample from the beginning, the middle and the end of the book."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.provider import Usage

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from ai_translator.desktop import QApplication, QSettings, Window
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_QT") == "1":
        raise
    QApplication = None


class Backend:
    def __init__(self):
        self.usage = Usage()
        self.requests = []

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        if "entries" in schema["properties"]:
            return {"entries": []}
        self.requests.append(payload)
        return {"translations": [{"id": block["id"], "text": "Он шёл" + " и шёл" * len(block["text"]) + "."} for block in payload["blocks"]]}


class SpreadTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        self.book = self.folder / "book.txt"
        # Nine paragraphs, each a batch of its own.
        self.book.write_text("\n\n".join(chr(0x4E00 + place) + "走" * (300 + place) + "。" for place in range(9)), encoding="utf-8")
        self.config = self.folder / "book.toml"
        self.config.write_text("batch_chars = 400\n", encoding="utf-8")

    def run_book(self, command, *arguments, status=0):
        backend, output = Backend(), io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: backend), \
                redirect_stdout(output), redirect_stderr(output):
            try:
                result = cli([command, "--config", str(self.config), *arguments, str(self.book)])
            except SystemExit as stop:
                result = stop.code
        self.assertEqual(result or 0, status, output.getvalue())
        return backend.requests, output.getvalue()

    def places(self, requests):
        return [ord(payload["blocks"][0]["text"][0]) - 0x4E00 for payload in requests]

    def test_the_places_are_even_and_see_the_text_around_them(self):
        requests, output = self.run_book("sample", "--spread")
        self.assertEqual(self.places(requests), [1, 4, 7])
        for payload, place in zip(requests, (1, 4, 7)):
            self.assertIn(chr(0x4E00 + place - 1), payload["preceding_source"])
            self.assertIn(chr(0x4E00 + place + 1), payload["following"])
            self.assertFalse(payload.get("preceding"))
        requests, _ = self.run_book("sample", "--spread", "--batches", "1", "--force")
        self.assertEqual(requests, [])
        self.assertEqual((self.folder / "book.sample.ru.txt").read_text(encoding="utf-8").count("走。"), 1)

    def test_more_places_than_the_book_has(self):
        requests, _ = self.run_book("sample", "--spread", "--batches", "50", "--parallel", "4")
        self.assertEqual(sorted(self.places(requests)), list(range(9)))

    def test_the_plan_names_the_places_and_counts_their_requests(self):
        output = self.run_book("inspect", "--for", "sample", "--spread", "--json-events")[1]
        events = {event["event"]: event for event in map(json.loads, output.splitlines())}
        self.assertIn("Пакеты 2, 5, 8", events["sample_range"]["message"])
        self.assertEqual((events["inspection"]["selected_batches"], events["inspection"]["batches"]), (3, 9))
        self.run_book("sample", "--spread")
        output = self.run_book("inspect", "--for", "sample", "--spread")[1]
        self.assertIn("Всё уже переведено: новых запросов не будет", output)

    def test_places_chosen_by_hand_do_not_go_with_it(self):
        for arguments in (("--start-batch", "2"), ("--chapter", "1")):
            self.assertIn("--spread сам выбирает места книги", self.run_book("sample", "--spread", *arguments, status=2)[1])
        self.assertIn("--spread применяется к sample", self.run_book("inspect", "--spread", status=2)[1])


@skipIf(QApplication is None, "PySide6 не установлен")
class WindowTests(TestCase):
    def test_the_window_asks_for_three_places(self):
        self.app = QApplication.instance() or QApplication([])
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name).resolve()
        preferences = QSettings(str(folder / "desktop.ini"), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=preferences):
            window = Window()
        self.addCleanup(window.deleteLater)
        book = folder / "book.txt"
        book.write_text("他走了。\n", encoding="utf-8")
        window.source.setText(str(book))
        window.operation.setCurrentIndex(window.operation.findData("sample"))
        self.assertTrue(window.start_batch.isEnabled())
        window.spread.click()
        self.assertEqual(window.batches.value(), 3)
        self.assertFalse(window.start_batch.isEnabled())
        arguments = window._arguments("sample", folder / "profile.toml", book, folder / "sample.txt", [])
        self.assertIn("--spread", arguments)
        self.assertNotIn("--start-batch", arguments)
        window.spread.click()
        self.assertIn("--start-batch", window._arguments("sample", folder / "profile.toml", book, folder / "sample.txt", []))
