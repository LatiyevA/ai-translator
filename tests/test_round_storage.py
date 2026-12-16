"""Round 24: the cache key, an interrupted cache write, output folders and cache error messages."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline, publication
from ai_translator.cli import main
from ai_translator.provider import Usage
from ai_translator.seal import KEY_FILE_ENV


class Fake:
    calls = 0

    def __init__(self, timeout):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        Fake.calls += 1
        return {"translations": [{"id": block["id"], "text": "Перевод."} for block in json.loads(data)["blocks"]]}


def run(*args):
    stdout, stderr = io.StringIO(), io.StringIO()
    with patch.object(pipeline, "provider_backend", lambda name, timeout: Fake(timeout)), \
            redirect_stdout(stdout), redirect_stderr(stderr):
        status = main([str(arg) for arg in args])
    return status, stdout.getvalue(), stderr.getvalue()


class StorageTests(TestCase):
    def setUp(self):
        # Resolved, because Windows may give the temporary folder as a short 8.3 name.
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.book = self.directory / "Book.txt"
        self.book.write_text("哈利来了。\n\n他走了。\n", encoding="utf-8")
        Fake.calls = 0

    def test_a_damaged_key_is_reported_before_any_request(self):
        key = self.directory / "key"
        key.write_bytes(os.urandom(32) + b"\n")
        with patch.dict(os.environ, {KEY_FILE_ENV: str(key)}):
            for _ in range(2):
                status, _, stderr = run("translate", self.book, "--no-auto-glossary", "--force")
                self.assertEqual(status, 1)
                self.assertIn("файл ключа кеша повреждён", stderr)
        self.assertEqual(Fake.calls, 0)
        with closing(sqlite3.connect(pipeline.default_state_path(self.book))) as db:
            self.assertEqual(db.execute("SELECT attempts FROM request_budget").fetchone(), (0,))

    def test_an_estimate_after_an_interrupted_cache_write_still_works(self):
        self.assertEqual(run("translate", self.book, "--no-auto-glossary")[0], 0)
        state = pipeline.default_state_path(self.book)
        # A run stopped in the middle of a write leaves the journal of that write behind.
        script = (
            "import os, sqlite3, sys\n"
            "db = sqlite3.connect(sys.argv[1]); db.execute('PRAGMA cache_size=1'); db.execute('BEGIN')\n"
            "for i in range(2000):\n"
            "    db.execute('INSERT INTO response_rejections VALUES (?, ?)', (str(i), 'x' * 500))\n"
            "os._exit(9)\n"
        )
        subprocess.run([sys.executable, "-c", script, str(state)], check=False)
        self.assertGreater(Path(f"{state}-journal").stat().st_size, 0)
        status, stdout, stderr = run("inspect", self.book, "--no-auto-glossary")
        self.assertEqual(status, 0, stderr)
        self.assertIn("кеш", stdout.casefold())
        with closing(sqlite3.connect(state)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM response_rejections").fetchone(), (0,))

    def test_an_output_folder_that_cannot_be_written_is_named_before_the_run(self):
        output = self.directory / "out" / "Book.ru.txt"
        output.parent.mkdir()
        refused = PermissionError(13, "Permission denied", str(output.parent / ".ai-translator-abc"))
        for force in (True, set(), {output}):
            with self.subTest(force=force), patch.object(publication, "NamedTemporaryFile", side_effect=refused), \
                    self.assertRaises(ValueError) as caught:
                publication.check_publication([output], force)
            self.assertIn(str(output.parent), str(caught.exception))
            self.assertNotIn(".ai-translator-abc", str(caught.exception))
        with patch.object(publication, "NamedTemporaryFile", side_effect=refused):
            status, _, stderr = run("translate", self.book, "--no-auto-glossary", "--force", "-o", output)
        self.assertEqual(status, 1)
        self.assertIn("папку вывода", stderr)
        self.assertEqual(Fake.calls, 0)

    def test_a_damaged_cache_is_named_with_what_removing_it_costs(self):
        state = pipeline.default_state_path(self.book)
        for content in (b"not a database at all" * 100, b"SQLite format 3\x00" + b"\x00" * 200):
            state.write_bytes(content)
            for command in ("inspect", "translate"):
                with self.subTest(content=content[:16], command=command):
                    extra = ("--force",) if command == "translate" else ()
                    status, _, stderr = run(command, self.book, "--no-auto-glossary", *extra)
                    self.assertEqual(status, 1)
                    self.assertIn(str(state), stderr)
                    self.assertIn("придётся запросить заново", stderr)
        self.assertEqual(Fake.calls, 0)
