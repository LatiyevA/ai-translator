"""Messages redirected to a full disk: no traceback, and a saved book is not reported as a failure."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from ai_translator import cli, pipeline
from ai_translator.provider import Usage

SOURCE = str(Path(__file__).resolve().parents[1] / "src")


class FullStream(io.StringIO):
    def write(self, text):
        raise OSError(28, "No space left on device")


@skipUnless(os.path.exists("/dev/full"), "needs /dev/full")
class FullDiskTests(TestCase):
    def test_an_error_message_to_a_full_disk_ends_without_a_traceback(self):
        with TemporaryDirectory() as directory, open("/dev/full", "w") as full:
            source = Path(directory) / "book.txt"
            source.write_text("雨。\n" * 50, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-m", "ai_translator.cli", "inspect", str(source / "missing"), "--json-events"],
                stdout=full, stderr=subprocess.PIPE, env={**os.environ, "PYTHONPATH": SOURCE}, timeout=60)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b"Traceback", result.stderr)


class Backend:
    def __init__(self, timeout):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        import json
        return {"translations": [{"id": block["id"], "text": "Он ушёл."} for block in json.loads(data)["blocks"]]}


class SavedBookTests(TestCase):
    def test_a_full_stdout_after_saving_does_not_fail_the_run(self):
        printed = {"saved": False}
        original = cli.write_outputs if hasattr(cli, "write_outputs") else None
        self.assertIsNotNone(original)

        def write_outputs(writers, overwrite):
            original(writers, overwrite)
            printed["saved"] = True
            sys.stdout = FullStream()

        with TemporaryDirectory() as directory:
            source = Path(directory) / "book.txt"
            source.write_text("他走了。\n", encoding="utf-8")
            output = Path(directory) / "book.ru.txt"
            stdout = sys.stdout
            try:
                with patch.object(cli, "write_outputs", write_outputs), \
                        patch.object(pipeline, "provider_backend", lambda name, timeout: Backend(timeout)):
                    code = cli.main(["translate", str(source), "-o", str(output), "--no-auto-glossary"])
            finally:
                sys.stdout = stdout
            self.assertTrue(printed["saved"])
            self.assertEqual(code, 0)
            self.assertTrue(output.exists())


class FullDiskOutputTests(TestCase):
    def run_translation(self, directory, *arguments):
        from ai_translator import publication

        source = Path(directory) / "book.txt"
        source.write_text("他走了。\n", encoding="utf-8")
        stderr = io.StringIO()
        with patch.object(publication, "_sync_prepared_file", side_effect=OSError(28, "No space left on device")), \
                patch.object(pipeline, "provider_backend", lambda name, timeout: Backend(timeout)), \
                patch.object(sys, "stderr", stderr):
            code = cli.main(["translate", str(source), "--no-auto-glossary", *arguments])
        return code, stderr.getvalue()

    def test_the_book_that_could_not_be_written_is_named_with_what_to_do(self):
        with TemporaryDirectory() as directory:
            glossary = Path(directory) / "terms.json"
            for arguments in ((), ("--save-glossary", str(glossary))):
                with self.subTest(arguments):
                    code, text = self.run_translation(directory, *arguments)
                    self.assertEqual(code, 1)
                    self.assertRegex(text, r"на диске закончилось место: \S*book\.ru\.txt\. Ответы модели сохранены")
            self.assertEqual([path.name for path in Path(directory).iterdir() if "sqlite" not in path.name], ["book.txt"])


class CacheErrorTests(TestCase):
    def test_every_cache_error_names_the_cache_file(self):
        import sqlite3

        path = Path("/books/.book.txt.ai-translator.sqlite3")
        for text in ("attempt to write a readonly database", "database or disk is full", "disk I/O error"):
            with self.subTest(text=text):
                self.assertIn(str(path), cli._cache_error(sqlite3.OperationalError(text), path))
        self.assertIn("запросить заново", cli._cache_error(sqlite3.DatabaseError("file is not a database"), path))


class ReadOnlyFolderTests(TestCase):
    def test_a_read_only_book_folder_points_to_state(self):
        from ai_translator import pipeline as pipeline_module
        from ai_translator import publication

        real_open = os.open

        def refusing(path, flags, *rest):
            if str(path).endswith(".lock"):
                raise PermissionError(13, "Permission denied", str(path))
            return real_open(path, flags, *rest)

        with TemporaryDirectory() as directory, patch.object(publication.os, "open", refusing):
            state = Path(directory) / ".book.txt.ai-translator.sqlite3"
            with self.assertRaisesRegex(ValueError, "--state"):
                with pipeline_module.open_state(state):
                    pass


class MessageWordsTests(TestCase):
    def test_the_way_out_names_the_option_and_the_window_field(self):
        import errno

        from ai_translator.desktop import window_words
        from ai_translator.errors import os_error
        from ai_translator.pipeline import GLOSSARY_WAY_OUT

        self.assertIn("--no-auto-glossary", GLOSSARY_WAY_OUT)
        self.assertIn("«Собирать термины автоматически»", window_words(GLOSSARY_WAY_OUT))
        self.assertNotIn("File too large", os_error(OSError(errno.EFBIG, "File too large", "book.ru.epub")))


class BusyFileTests(TestCase):
    """Windows refuses to replace a file that another program holds for a moment."""

    def replace(self, refusals: int):
        from ai_translator import publication

        real, tried = Path.replace, []

        def replace(source, target):
            tried.append(target)
            if len(tried) <= refusals:
                raise PermissionError(13, "Access is denied")
            return real(source, target)

        with TemporaryDirectory() as directory, patch.object(publication, "_MOVE_PAUSES", (0, 0)), \
                patch.object(Path, "replace", replace):
            source, target = Path(directory, "new"), Path(directory, "book.txt")
            source.write_text("new", encoding="utf-8")
            target.write_text("old", encoding="utf-8")
            try:
                publication.replace_file(source, target)
            finally:
                self.assertEqual(target.read_text(encoding="utf-8"), "new" if refusals < 3 else "old")
        return len(tried)

    def test_a_file_held_for_a_moment_is_replaced(self):
        self.assertEqual(self.replace(2), 3)

    def test_a_file_that_stays_held_is_an_error(self):
        with self.assertRaises(PermissionError):
            self.replace(3)
