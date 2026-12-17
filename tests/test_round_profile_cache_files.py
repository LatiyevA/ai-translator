"""A foreign SQLite file as the cache, profile error messages, and what a killed run leaves in the folder."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import os
import sqlite3
import time
import tomllib
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator.cli import main as cli
from ai_translator.config import ModelSettingError, load_config
from ai_translator.errors import toml_error
from ai_translator.publication import check_publication, is_publication_sidecar, validate_job_paths


class Folder(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def run_cli(self, *args) -> tuple[int, str]:
        stderr = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
            status = cli([str(arg) for arg in args])
        return status, stderr.getvalue()


class ForeignCacheTests(Folder):
    def foreign(self) -> Path:
        path = self.directory / "other.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE responses (id INTEGER PRIMARY KEY, text TEXT)")
            db.execute("INSERT INTO responses (text) VALUES ('чужие данные')")
        return path

    def tables(self, path: Path) -> set[str]:
        with closing(sqlite3.connect(path)) as db:
            return {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    def test_translate_refuses_the_file_and_leaves_it_as_it_was(self):
        book = self.directory / "book.txt"
        book.write_text("第一章\n你好。\n", encoding="utf-8")
        state = self.foreign()
        with patch("ai_translator.pipeline.Codex", side_effect=AssertionError("Запросов быть не должно")):
            status, log = self.run_cli("translate", book, "--state", state, "-o", self.directory / "out.txt",
                                       "--no-auto-glossary")
        self.assertEqual(status, 1)
        self.assertIn("Файл кеша не похож на кеш ai-translator: в таблице responses нет столбцов key, body.", log)
        self.assertEqual(self.tables(state), {"responses"})

    def test_inspect_refuses_the_file(self):
        book = self.directory / "book.txt"
        book.write_text("第一章\n你好。\n", encoding="utf-8")
        state = self.foreign()
        status, log = self.run_cli("inspect", book, "--state", state, "--no-auto-glossary")
        self.assertEqual(status, 1)
        self.assertIn("не похож на кеш ai-translator", log)
        self.assertEqual(self.tables(state), {"responses"})


class ProfileMessageTests(Folder):
    def test_value_errors_name_the_profile(self):
        profile = self.directory / "p.toml"
        cases = (
            ('Provider = "codex"\n', f"Профиль {profile}: неизвестные настройки: Provider."),
            ("timeout = 1.5\n", f"Профиль {profile}: timeout должен быть"),
        )
        for content, expected in cases:
            with self.subTest(content=content):
                profile.write_text(content, encoding="utf-8")
                with self.assertRaises(ValueError) as caught:
                    load_config(profile, None)
                self.assertTrue(str(caught.exception).startswith(expected), str(caught.exception))

    def test_a_model_error_keeps_what_the_window_needs(self):
        profile = self.directory / "p.toml"
        profile.write_text('[glossary]\nmodel = "gpt x"\n', encoding="utf-8")
        with self.assertRaises(ModelSettingError) as caught:
            load_config(profile, None)
        self.assertEqual((caught.exception.stage, caught.exception.field), ("glossary", "model"))
        self.assertTrue(str(caught.exception).startswith(f"Профиль {profile}: [glossary] model"))

    def test_toml_errors_at_the_end_of_a_file_say_where_and_what(self):
        cases = (
            ("a = 1\na = 2", "значение задано повторно"),
            ("timeout = ", "нет значения или оно записано неверно"),
            ('style = """abc', "строка не закрыта кавычками"),
        )
        for content, expected in cases:
            with self.subTest(content=content):
                with self.assertRaises(tomllib.TOMLDecodeError) as caught:
                    tomllib.loads(content)
                message = toml_error(caught.exception)
                self.assertIn(expected, message)
                self.assertRegex(message, r"\((?:в конце файла|строка \d+)")


class PublicationTests(Folder):
    def test_existing_file_hint_matches_replace_existing(self):
        glossary = self.directory / "g.json"
        glossary.write_text("{}", encoding="utf-8")
        book = self.directory / "book.ru.txt"
        with self.assertRaises(ValueError) as caught:
            validate_job_paths([], None, [book, glossary], {book})
        self.assertIn(f"добавьте --replace-existing {glossary} или укажите --force вместо --replace-existing",
                      str(caught.exception))
        with self.assertRaises(ValueError) as caught:
            validate_job_paths([], None, [glossary], False)
        self.assertIn("Для замены укажите --force.", str(caught.exception))

    def test_probe_files_left_by_a_killed_run_are_swept(self):
        old = [self.directory / ".ai-translator-lr7ql7ww", self.directory / ".ai-translator-lr7ql7ww-probe"]
        fresh = self.directory / ".ai-translator-abcd1234"
        kept = self.directory / ".ai-translator-zzzz9999"
        for path in (*old, fresh, kept):
            path.touch()
        kept.write_text("not a probe", encoding="utf-8")
        hour_ago = time.time() - 7200
        for path in (*old, kept):
            os.utime(path, (hour_ago, hour_ago))
        self.assertTrue(is_publication_sidecar(old[1]))
        check_publication([self.directory / "book.ru.txt"], False)
        self.assertEqual([path.exists() for path in old], [False, False])
        self.assertTrue(fresh.exists())
        self.assertTrue(kept.exists())
        leftovers = sorted(path.name for path in self.directory.iterdir())
        self.assertEqual(leftovers, sorted([fresh.name, kept.name]))
