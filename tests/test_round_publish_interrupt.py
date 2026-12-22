"""Ctrl+C or a stop that arrives after the outputs were published does not undo the success."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import publication
from ai_translator.publication import write_outputs


class PublishInterruptTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def interrupt_once(self, name: str):
        real = getattr(publication, name)
        calls = {"count": 0}

        def interrupting(*args, **kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                raise KeyboardInterrupt
            return real(*args, **kwargs)
        return patch.object(publication, name, interrupting)

    def test_an_interrupt_during_the_cleanup_of_a_committed_pair_is_absorbed(self):
        book, glossary = self.folder / "book.ru.txt", self.folder / "g.json"
        real = publication._read_journal
        state = {"interrupted": False}

        def committed_then_interrupt(journal, transaction):
            committed, entries = real(journal, transaction)
            if committed and not state["interrupted"]:
                state["interrupted"] = True
                raise KeyboardInterrupt
            return committed, entries

        with patch.object(publication, "_read_journal", committed_then_interrupt):
            write_outputs([(book, lambda path: path.write_text("книга", encoding="utf-8")),
                           (glossary, lambda path: path.write_text("{}", encoding="utf-8"))], False)
        self.assertTrue(state["interrupted"])
        self.assertEqual(book.read_text(encoding="utf-8"), "книга")
        self.assertEqual(glossary.read_text(encoding="utf-8"), "{}")
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), ["book.ru.txt", "g.json"])

    def test_an_interrupt_after_a_single_output_was_published_is_absorbed(self):
        book = self.folder / "book.ru.txt"
        with self.interrupt_once("_sync_directory"):
            write_outputs([(book, lambda path: path.write_text("книга", encoding="utf-8"))], False)
        self.assertEqual(book.read_text(encoding="utf-8"), "книга")
        self.assertEqual([path.name for path in self.folder.iterdir()], ["book.ru.txt"])

    def test_an_interrupt_before_the_output_is_published_still_stops_the_run(self):
        book = self.folder / "book.ru.txt"

        def interrupted(path):
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            write_outputs([(book, interrupted)], False)
        self.assertEqual(list(self.folder.iterdir()), [])
