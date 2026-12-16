import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main

from ai_translator.cli import main as cli
from ai_translator.paths import default_output
from ai_translator.pipeline import default_state_path


class EmptyBookTests(TestCase):
    """A book with no Chinese text needs no requests, so nothing should be left next to it."""

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.directory / "notes.txt"
        self.source.write_text("Chapter 1\nNo Chinese here.\n", encoding="utf-8")

    def invoke(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            status = cli(list(map(str, args)))
        self.assertEqual(status, 0, stderr.getvalue() or stdout.getvalue())
        return [json.loads(line) for line in stdout.getvalue().splitlines()]

    def test_translating_leaves_no_cache_file_and_no_output(self):
        events = self.invoke("translate", "--json-events", "--no-auto-glossary", self.source)
        notice = next(event for event in events if event["event"] == "notice")
        self.assertIn("не найден", notice["message"])
        self.assertEqual(notice["outputs"], [])
        self.assertFalse(default_state_path(self.source).exists())
        self.assertFalse(default_output(self.source, "translate").exists())
        self.assertEqual(sorted(path.name for path in self.directory.iterdir()), ["notes.txt"])

    def test_a_new_total_limit_is_still_stored(self):
        self.invoke("translate", "--json-events", "--no-auto-glossary", "--max-total-calls", "5", self.source)
        self.assertTrue(default_state_path(self.source).exists())

    def test_a_requested_glossary_is_still_written(self):
        glossary = self.directory / "terms.json"
        self.invoke("translate", "--json-events", "--no-auto-glossary", "--save-glossary", glossary, self.source)
        self.assertEqual(json.loads(glossary.read_text(encoding="utf-8")), {})

    def test_inspection_says_that_no_text_was_found(self):
        events = self.invoke("inspect", "--json-events", "--no-auto-glossary", self.source)
        replay = next(event for event in events if event["event"] == "cache_replay")
        self.assertIn("не найден", replay["message"])
        self.assertTrue(replay["complete"])


if __name__ == "__main__":
    main()
