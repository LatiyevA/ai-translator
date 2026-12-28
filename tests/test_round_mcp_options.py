"""Every option of the MCP tools is one the command line understands, and an estimate takes those of the run."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator.cli import _parser
from ai_translator.mcp_server import ACTIONS, ServerError, Translator

REQUEST_OPTIONS = {"leave_failed": True, "character_notes": True, "fresh_context": True, "skip_site_lines": True}


class McpOptionTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.book = Path(temporary.name).resolve() / "book.txt"
        self.book.write_text("他走了。\n", encoding="utf-8")
        self.translator = Translator()

    def test_the_options_reach_the_command_line(self):
        for action in ACTIONS:
            with self.subTest(action=action):
                with patch.object(Translator, "_plan", lambda self, action, arguments: arguments):
                    estimate = _parser().parse_args(self.translator.estimate(str(self.book), action, "codex", **REQUEST_OPTIONS))
                with patch.object(Translator, "_launch", lambda self, action, source, provider, arguments, **options: arguments):
                    run = _parser().parse_args(self.translator.start_job(action, str(self.book), "codex", wait_for_limit=True,
                                                                         **REQUEST_OPTIONS))
                self.assertEqual(run.command, action)
                self.assertEqual(estimate.operation, action)
                for parsed in (estimate, run):
                    self.assertTrue(parsed.character_notes and parsed.skip_site_lines)
                    if action != "glossary":
                        self.assertTrue(parsed.leave_failed and parsed.fresh_context)

    def test_nothing_is_added_unasked(self):
        with patch.object(Translator, "_plan", lambda self, action, arguments: arguments):
            arguments = self.translator.estimate(str(self.book))
        self.assertFalse({"--leave-failed", "--character-notes", "--fresh-context"} & set(arguments))

    def test_a_ready_translation_goes_with_the_book(self):
        ready = self.book.with_name("ready.txt")
        ready.write_text("Он ушёл.\n", encoding="utf-8")
        with patch.object(Translator, "_plan", lambda self, action, arguments: arguments):
            estimate = _parser().parse_args(self.translator.estimate(str(self.book), "translate", "codex", ready=str(ready), edit=True, edit_ready=True))
        with patch.object(Translator, "_launch", lambda self, action, source, provider, arguments, **options: arguments):
            run = _parser().parse_args(self.translator.start_job("translate", str(self.book), "codex", ready=str(ready), edit=True, edit_ready=True))
        for parsed in (estimate, run):
            self.assertEqual((parsed.ready, parsed.edit_ready), (ready, True))
        for action in ("sample", "glossary"):
            with self.assertRaisesRegex(ServerError, "action=translate"):
                self.translator.start_job(action, str(self.book), "codex", ready=str(ready))

    def test_the_finished_part_takes_the_options_of_its_run(self):
        seen = []

        def quick(self, arguments):
            seen.extend(arguments)
            return 0, [{"event": "partial", "finished": 1, "batches": 2}, {"event": "output", "path": "x"}], ""

        with patch.object(Translator, "_quick", quick):
            self.translator.save_partial(str(self.book), "codex", bilingual=True, name_list=True, footnotes=True, **REQUEST_OPTIONS)
        parsed = _parser().parse_args(seen)
        self.assertTrue(parsed.partial and parsed.leave_failed and parsed.fresh_context and parsed.character_notes)
        self.assertTrue(parsed.bilingual and parsed.name_list and parsed.footnotes)
        with patch.object(Translator, "_launch", lambda self, action, source, provider, arguments: arguments):
            self.assertIn("--bilingual", self.translator.start_job("translate", str(self.book), "codex", bilingual=True))
            self.assertIn("--name-list", self.translator.start_job("translate", str(self.book), "codex", name_list=True))
            self.assertIn("--footnotes", self.translator.start_job("translate", str(self.book), "codex", footnotes=True))
            self.assertIn("--mend-of=meaning_changed,speech_lost", self.translator.start_job("translate", str(self.book), "codex", mend_of=["meaning_changed", "speech_lost"]))
            self.assertIn("--mend", self.translator.start_job("translate", str(self.book), "codex", mend=True))
            for option in ("bilingual", "name_list", "footnotes", "mend"):
                with self.assertRaises(ServerError):
                    self.translator.start_job("sample", str(self.book), "codex", **{option: True})


    def test_the_first_chapters_of_a_long_book(self):
        with patch.object(Translator, "_plan", lambda self, action, arguments: arguments), \
                patch.object(Translator, "_launch", lambda self, action, source, provider, arguments: arguments):
            for arguments in (self.translator.estimate(str(self.book), until_chapter=5), self.translator.start_job("translate", str(self.book), "codex", until_chapter=5)):
                self.assertEqual(_parser().parse_args(arguments).until_chapter, 5)
            with self.assertRaisesRegex(ServerError, "целым числом от 1"):
                self.translator.start_job("translate", str(self.book), "codex", until_chapter=0)


if __name__ == "__main__":
    from unittest import main
    main()
