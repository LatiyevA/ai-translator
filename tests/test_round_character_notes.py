"""--character-notes: the automatic glossary records who a character is, and the translation sees it."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_fixes_desktop as base
from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.config import parse_config
from ai_translator.pipeline import _entries, parse_glossary
from ai_translator.provider import Usage
from test_fixes_desktop import QApplication


class Backend:
    asked: list = []

    def __init__(self, *_args):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        self.asked.append((payload, instructions, schema))
        if "entries" in schema["properties"]:
            entries = [{"zh": "黛玉", "ru": "Дайюй", "note": "девушка, говорит язвительно"},
                       {"zh": "潇湘馆", "ru": "павильон Сяосян", "note": ""}]
            if "note" not in schema["properties"]["entries"]["items"]["properties"]:
                entries = [{"zh": entry["zh"], "ru": entry["ru"]} for entry in entries]
            return {"entries": entries}
        return {"translations": [{"id": block["id"], "text": "Дайюй вернулась в павильон Сяосян."}
                                 for block in payload["blocks"]]}


class CharacterNoteTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        self.book = self.folder / "book.txt"
        self.book.write_text("黛玉回了潇湘馆。\n", encoding="utf-8")
        self.terms = self.folder / "terms.json"

    def run_book(self, *arguments):
        Backend.asked = []
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", Backend), redirect_stdout(output), redirect_stderr(output):
            status = cli(["translate", "--force", "--save-glossary", str(self.terms), *arguments, str(self.book)])
        self.assertEqual(status, 0, output.getvalue())
        return list(Backend.asked)

    def test_the_translation_gets_the_note_and_the_file_keeps_it(self):
        glossary, translation = self.run_book("--character-notes")
        self.assertIn("пол, если он ясен", glossary[1])
        self.assertEqual(translation[0]["term_notes"], {"黛玉": "девушка, говорит язвительно"})
        self.assertEqual(translation[0]["glossary"], {"黛玉": "Дайюй", "潇湘馆": "павильон Сяосян"})
        saved = parse_glossary(self.terms.read_text(encoding="utf-8"))
        self.assertEqual(saved["黛玉"]["note"], "девушка, говорит язвительно")
        self.assertEqual(saved["潇湘馆"], "павильон Сяосян")
        config = self.folder / "settings.toml"
        config.write_text("character_notes = true\n", encoding="utf-8")
        self.assertEqual(self.run_book("--config", str(config), "--max-calls", "0"), [])

    def test_without_the_option_the_requests_stay_as_they_were(self):
        glossary, translation = self.run_book()
        self.assertEqual(glossary[1], f"{pipeline.GUIDANCE}\n\n{pipeline.GLOSSARY_PROMPT}")
        self.assertEqual(glossary[2], pipeline.GLOSSARY_SCHEMA)
        self.assertNotIn("term_notes", translation[0])

    def test_an_unusable_note_is_dropped_and_a_long_one_cut(self):
        def note(value):
            entry = _entries({"entries": [{"zh": "黛玉", "ru": "Дайюй", "note": value}]}, ["黛玉来了"], {})["黛玉"]
            return entry if isinstance(entry, str) else entry["note"]

        for value in ("", " ", "女", "—", 5, None, "дев\x00ушка"):
            self.assertEqual(note(value), "Дайюй", value)
        self.assertEqual(note(" девушка,\n умна "), "девушка, умна")
        long = note("очень " * 90)
        self.assertLessEqual(len(long), pipeline.MAX_NOTE)
        self.assertTrue(long.endswith("очень"))

    def test_the_profile_takes_only_true_or_false(self):
        self.assertFalse(parse_config("").character_notes)
        self.assertTrue(parse_config("character_notes = true").character_notes)
        with self.assertRaisesRegex(ValueError, "character_notes"):
            parse_config('character_notes = "да"')


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class WindowTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window

    def test_the_check_box_goes_through_the_profile(self):
        window = self.window
        self.assertNotIn("character_notes", window._profile_text())
        window.character_notes.setChecked(True)
        text = window._profile_text()
        self.assertTrue(parse_config(text).character_notes)
        window.character_notes.setChecked(False)
        window._apply_profile(parse_config(text))
        self.assertTrue(window.character_notes.isChecked())
        window.auto_glossary.setChecked(False)
        self.assertFalse(window.character_notes.isEnabled())
        window.operation.setCurrentIndex(window.operation.findData("glossary"))
        self.assertTrue(window.character_notes.isEnabled())


if __name__ == "__main__":
    from unittest import main
    main()
