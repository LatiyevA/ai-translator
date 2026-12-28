"""A glossary entry may carry a note for the model: who the character is and how they speak."""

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
from ai_translator.pipeline import expand_glossary, glossary_notes, parse_glossary
from ai_translator.provider import Usage
from test_fixes_desktop import QApplication

NOTE = "девушка, говорит язвительно"
ENTRY = {"ru": "Линь Дайюй", "strict": False, "aliases": ["黛玉"], "note": NOTE}


class Backend:
    asked: list = []

    def __init__(self, *_args):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        self.asked.append((payload, instructions))
        return {"translations": [{"id": block["id"], "text": "Линь Дайюй пришла." if "黛玉" in block["text"] else "Стемнело."}
                                 for block in payload["blocks"]]}


class TermNoteTests(TestCase):
    def test_the_note_is_kept_apart_from_the_rendering(self):
        glossary = parse_glossary(json.dumps({"林黛玉": ENTRY, "天": "небо", "王": {"ru": "Ван", "note": " старик\n "}}))
        self.assertEqual(glossary["林黛玉"], {"ru": "Линь Дайюй", "forms": [], "aliases": ["黛玉"], "strict": False, "note": NOTE})
        self.assertEqual(expand_glossary(glossary), {"林黛玉": "Линь Дайюй", "黛玉": "Линь Дайюй", "天": "небо",
                                                     "王": {"ru": "Ван", "forms": []}})
        self.assertEqual(glossary_notes(glossary), {"林黛玉": NOTE, "黛玉": NOTE, "王": "старик"})
        self.assertEqual(parse_glossary(json.dumps(glossary)), glossary)
        for wrong in (5, "н" * 301, "a\x00b"):
            with self.assertRaisesRegex(ValueError, "note"):
                parse_glossary(json.dumps({"林黛玉": {**ENTRY, "note": wrong}}))

    def test_only_the_requests_with_the_term_carry_the_note(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory).resolve()
            book, terms, config = folder / "book.txt", folder / "terms.json", folder / "settings.toml"
            book.write_text("黛玉来了。" + "。" * 390 + "\n\n天黑了。" + "。" * 390 + "\n", encoding="utf-8")
            config.write_text("batch_chars = 400\n", encoding="utf-8")

            def run(entry, *arguments):
                terms.write_text(json.dumps({"林黛玉": entry}, ensure_ascii=False), encoding="utf-8")
                Backend.asked = []
                output = io.StringIO()
                with patch.object(pipeline, "provider_backend", Backend), redirect_stdout(output), redirect_stderr(output):
                    status = cli(["translate", "--no-auto-glossary", "--force", "--config", str(config), "--glossary",
                                  str(terms), *arguments, str(book)])
                self.assertEqual(status, 0, output.getvalue())
                return list(Backend.asked)

            plain = run({**ENTRY, "note": ""})
            self.assertEqual(len(plain), 2)
            self.assertFalse([1 for payload, instructions in plain if "term_notes" in payload or "term_notes" in instructions])
            # Only the batch that names the character is asked again, and editing sees the note too.
            asked = run(ENTRY, "--edit")
            drafts = [(payload, instructions) for payload, instructions in asked if "draft" not in payload]
            edits = [(payload, instructions) for payload, instructions in asked if "draft" in payload]
            self.assertEqual((len(drafts), len(edits)), (1, 2))
            for payload, instructions in (drafts[0], edits[0]):
                self.assertEqual(payload["term_notes"], {"黛玉": NOTE})
                self.assertIn("term_notes", instructions)
            self.assertNotIn("term_notes", edits[1][0])


@skipIf(QApplication is None, "Нужен Qt для десктопных тестов")
class GlossaryEditorTests(TestCase):
    setUpClass = base.DesktopFixTests.__dict__["setUpClass"]
    setUp = base.DesktopFixTests.setUp
    _open_window = base.DesktopFixTests._open_window
    _close_window = base.DesktopFixTests._close_window

    def test_the_editor_shows_and_keeps_the_note(self):
        from ai_translator.desktop_dialogs import FOOTNOTE, NOTE as COLUMN, GlossaryDialog
        path = self.directory / "terms.json"
        path.write_text(json.dumps({"林黛玉": ENTRY, "天": "небо"}, ensure_ascii=False), encoding="utf-8")
        dialog = GlossaryDialog(path, self.window)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog.table.item(0, COLUMN).text(), NOTE)
        dialog.table.item(1, COLUMN).setText("здесь имя собаки")
        self.assertNotEqual(dialog._snapshot(), dialog.initial)
        saved = json.loads(dialog._content())
        self.assertEqual(saved["林黛玉"]["note"], NOTE)
        self.assertEqual(saved["天"], {"ru": "небо", "forms": [], "strict": False, "note": "здесь имя собаки"})
        dialog.table.item(1, COLUMN).setText("")
        dialog.table.item(1, FOOTNOTE).setText("верховное божество")
        self.assertEqual(json.loads(dialog._content())["天"], {"ru": "небо", "forms": [], "strict": False, "footnote": "верховное божество"})
        dialog.table.item(1, FOOTNOTE).setText("")
        self.assertEqual(json.loads(dialog._content())["天"], "небо")


if __name__ == "__main__":
    from unittest import main
    main()
