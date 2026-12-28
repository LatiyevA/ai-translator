"""Round 262: the volumes of a series share one list of names, and a book keeps the names it began with."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import sqlite3
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.provider import Usage
from ai_translator.renaming import Renames
from ai_translator.series import add_names, load_series, with_names

NAMES = {"陈伟": "Чен Вей", "林月": "Линь Юэ", "王明": "Ван Мин"}


class Backend:
    """Finds the names of its batch and writes them into the translation; the names it was given win."""

    def __init__(self):
        self.usage = Usage()
        self.stages = []

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        if "entries" in schema["properties"]:
            self.stages.append("glossary")
            return {"entries": [{"zh": zh, "ru": ru} for zh, ru in NAMES.items() if zh in data]}
        self.stages.append("translate")
        known = {**NAMES, **{zh: ru for zh, ru in payload.get("glossary", {}).items() if isinstance(ru, str)}}
        return {"translations": [{"id": block["id"], "text": f"{next(ru for zh, ru in known.items() if zh in block['text'])} пришёл."}
                                 for block in payload["blocks"]]}


class SeriesTests(TestCase):
    def setUp(self):
        # The odd spelling of the model is how the names of the series are told from others here.
        self.enterContext(patch.object(pipeline, "name_doubts", lambda *_: []))
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.series = self.folder / "имена.json"

    def run_cli(self, command, book, *options):
        backend, out, err = Backend(), io.StringIO(), io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: backend), redirect_stdout(out), redirect_stderr(err):
            code = cli([command, str(self.folder / book), "--json-events", *map(str, options)])
        events = {}
        for line in out.getvalue().splitlines():
            event = json.loads(line)
            events[event["event"]] = event
        return code, backend.stages, events

    def translate(self, book, *options):
        return self.run_cli("translate", book, "--series", self.series, "--force", *options)

    def book(self, name, text):
        (self.folder / name).write_text(text, encoding="utf-8")

    def text(self, name):
        return (self.folder / name).read_text(encoding="utf-8")

    def test_the_next_volume_takes_the_names_and_the_first_one_is_not_asked_again(self):
        self.book("1.txt", "陈伟来了。\n")
        self.book("2.txt", "陈伟来了。\n\n林月来了。\n")
        code, _, events = self.translate("1.txt")
        self.assertEqual((code, events["series_saved"]["added"]), (0, 1))
        self.assertNotIn("series", events)
        self.assertEqual(load_series(self.series), {"陈伟": "Чен Вей"})
        # The reader corrects the name in the finished volume, and the list of the series follows.
        code, stages, events = self.translate("1.txt", "--rename", "Чен Вей=Чэнь Вэй")
        self.assertEqual((code, stages, events["series_saved"]["changed"]), (0, [], 1))
        self.assertEqual(load_series(self.series), {"陈伟": "Чэнь Вэй"})
        code, _, events = self.translate("2.txt")
        self.assertEqual((code, events["series"]["names"], events["series_saved"]["added"]), (0, 1, 1))
        self.assertIn("Чэнь Вэй пришёл.", self.text("2.ru.txt"))
        self.assertEqual(load_series(self.series), {"陈伟": "Чэнь Вэй", "林月": "Линь Юэ"})
        # The first volume again: it keeps the names it began with, so nothing is requested.
        code, stages, events = self.translate("1.txt")
        self.assertEqual((code, stages), (0, []))
        self.assertNotIn("series_saved", events)
        self.assertEqual((events["series"]["names"], events["series"]["later"]), (0, 2))
        self.assertIn("Чэнь Вэй пришёл.", self.text("1.ru.txt"))
        # So do the plan and the finished part of the second one.
        self.series.write_text(json.dumps({"陈伟": "Чан Вэй", "王明": "Ван Мин"}, ensure_ascii=False), encoding="utf-8")
        _, _, events = self.run_cli("inspect", "2.txt", "--series", self.series)
        self.assertEqual(events["new_requests"]["requests"] if "new_requests" in events else 0, 0)
        code, stages, events = self.translate("2.txt", "--partial")
        self.assertEqual((code, stages, events["partial"]["finished"]), (0, [], 1))

    def test_an_own_glossary_goes_first_and_a_sample_leaves_the_book_unbegun(self):
        self.series.write_text('{"陈伟": "Чан Вэй"}', encoding="utf-8")
        self.book("1.txt", "陈伟来了。\n")
        own = self.folder / "own.json"
        own.write_text('{"陈伟": "Чэнь Вэй"}', encoding="utf-8")
        before = self.series.read_bytes()
        code, _, events = self.run_cli("sample", "1.txt", "--series", self.series, "--force")
        self.assertEqual((code, events["series"]["names"], self.series.read_bytes()), (0, 1, before))
        self.assertNotIn("series_saved", events)
        self.series.write_text('{"陈伟": "Чан Вэй", "林月": "Линь Юэ"}', encoding="utf-8")
        code, _, events = self.translate("1.txt", "--glossary", own)
        self.assertEqual((code, events["series"]["names"], events["series"]["later"]), (0, 2, 0))
        self.assertIn("Чэнь Вэй", self.text("1.ru.txt"))
        self.assertEqual(load_series(self.series)["陈伟"], "Чан Вэй")

    def test_names_from_a_cache_made_elsewhere_are_not_taken(self):
        self.book("1.txt", "陈伟来了。\n")
        self.translate("1.txt")
        with closing(sqlite3.connect(next(self.folder.glob("*.sqlite*")))) as db, db:
            db.execute("UPDATE series_names SET body = ?", ('{"陈伟": "Чужой"}',))
        _, _, events = self.translate("1.txt")
        self.assertEqual(events["series"]["names"], 1)
        self.assertNotIn("Чужой", self.text("1.ru.txt"))

    def test_a_file_that_cannot_be_written_does_not_undo_the_book(self):
        self.book("1.txt", "陈伟来了。\n")
        with patch("ai_translator.series.write_outputs", side_effect=PermissionError(13, "denied", str(self.series))):
            code, _, events = self.translate("1.txt")
        self.assertEqual(code, 0)
        self.assertIn("не добавлены в файл серии", events["notice"]["message"])
        self.assertTrue((self.folder / "1.ru.txt").exists())
        code, stages, events = self.translate("1.txt")
        self.assertEqual((code, stages, events["series_saved"]["added"]), (0, [], 1))

    def test_a_wrong_path_is_named_before_any_request(self):
        self.book("1.txt", "陈伟来了。\n")
        for path in (self.folder, self.folder / "имена.csv", self.folder / "нет" / "имена.json"):
            with self.subTest(path):
                code, stages, events = self.run_cli("translate", "1.txt", "--series", path)
                self.assertEqual((code, stages), (2, []))
                self.assertIn("--series ждёт путь", events["usage_error"]["message"])
        code, stages, _ = self.translate("1.txt", "--save-glossary", self.series)
        self.assertEqual((code, stages), (1, []))

    def test_one_spelling_belongs_to_one_name(self):
        entry = {"ru": "Гермиона", "forms": ["Гермионы"], "aliases": ["妙丽"]}
        self.assertEqual(with_names({"妙丽": "Гермиона"}, [("赫敏", entry), ("哈利", "Гарри")]), {"妙丽": "Гермиона", "哈利": "Гарри"})
        self.assertEqual(add_names(self.series, {"赫敏": entry}, Renames({"Гермиона": "Эрмиона"})), 1)
        self.assertEqual(load_series(self.series), {"赫敏": {"ru": "Эрмиона", "forms": ["Эрмионы"], "aliases": ["妙丽"]}})
