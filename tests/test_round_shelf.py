"""Round 513: a folder with several books is translated book by book."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main
from ai_translator.ebook import Novel, Section, writer
from ai_translator.joining import shelf
from ai_translator.provider import Usage


class Backend:
    usage = Usage()

    def check(self):
        return True

    def complete(self, model, instructions, data, schema):
        return {"translations": [{"id": block["id"], "text": "Он ушёл в снег."} for block in json.loads(data)["blocks"]]}


class ShelfTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve() / "тома"
        self.folder.mkdir()

    def run_cli(self, *arguments, code=0):
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: Backend()), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(main([*map(str, arguments), str(self.folder)]) or 0, code, output.getvalue())
        return output.getvalue()

    def book(self, name):
        path = self.folder / name
        writer(path, lambda _: Novel("雪夜", "", [Section("第一章 雪", 1, [f"他走了{name}。"])], datetime(2026, 1, 2, tzinfo=timezone.utc)))(path)

    def test_every_volume_has_its_turn(self):
        for name in ("雪夜2.epub", "雪夜10.epub", "雪夜1.fb2"):
            self.book(name)
        printed = self.run_cli("translate", "--no-auto-glossary")
        places = [printed.index(f"Книга {number} из 3: {name}\n") for number, name in enumerate(("雪夜1.fb2", "雪夜2.epub", "雪夜10.epub"), 1)]
        self.assertEqual(places, sorted(places))
        self.assertEqual({path.name for path in self.folder.iterdir() if ".ru." in path.name and not path.name.startswith(".")}, {"雪夜1.ru.fb2", "雪夜2.ru.epub", "雪夜10.ru.epub"})
        # The next run takes only what is new, and never its own results.
        self.book("雪夜11.epub")
        printed = self.run_cli("translate", "--no-auto-glossary")
        self.assertEqual(printed.count("Перевод уже есть, пропущена."), 3)
        self.assertTrue((self.folder / "雪夜11.ru.epub").exists())
        events = [json.loads(line) for line in self.run_cli("inspect", "--json-events").splitlines()]
        self.assertEqual([event["number"] for event in events if event["event"] == "book"], [1, 2, 3, 4])

    def test_what_belongs_to_one_book_is_refused(self):
        self.book("雪夜1.epub")
        self.book("雪夜2.epub")
        self.assertIn("--output применяется к одной книге, а в папке «тома» их 2.", self.run_cli("translate", "-o", self.folder / "x.epub", code=2))

    def test_chapters_stay_chapters(self):
        for number in (1, 2):
            (self.folder / f"第{number}章.txt").write_text(f"第{number}章\n他走了。\n", encoding="utf-8")
        self.assertEqual(shelf(self.folder), [])
        self.book("别的书.epub")
        self.assertEqual(shelf(self.folder), [])
        for number in (1, 2):
            (self.folder / f"第{number}章.txt").unlink()
        self.assertEqual([path.name for path in shelf(self.folder)], ["别的书.epub"])
