"""Interruptions: other lanes after a failure, a closed progress stream, nohup, folders without file locks."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import errno
import io
import json
import signal
import sqlite3
import threading
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import _install_termination_handlers
from ai_translator.cli import main as cli
from ai_translator.config import parse_config
from ai_translator.provider import ProviderError, Usage
from ai_translator.publication import exclusive_lock

TEXTS = {"第一章": "Глава первая", "第二章": "Глава вторая", "第三章": "Глава третья",
         "哈利推开门。": "Гарри толкнул дверь.", "赫敏笑了。": "Гермиона улыбнулась.", "罗恩走进来。": "Рон вошёл."}
BOOK = "第一章\n哈利推开门。\n\n第二章\n赫敏笑了。\n\n第三章\n罗恩走进来。\n"


class FailingFirstChapter:
    log: list = []
    lock = threading.Lock()
    # On a slow computer the last lane would start after the failure, and send nothing.
    together = threading.Barrier(3)

    def __init__(self, timeout):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        stage = "edit" if "draft" in payload else "translate"
        first = payload["blocks"][0]["text"]
        with self.lock:
            self.log.append((stage, first))
        if stage == "translate":
            self.together.wait(30)
        if first == "第一章" and stage == "translate":
            raise ProviderError("boom")
        time.sleep(0.4)
        return {"translations": [{"id": block["id"], "text": TEXTS[block["text"]]} for block in payload["blocks"]]}


class LaneTests(TestCase):
    def test_other_lanes_send_no_new_request_after_a_failure(self):
        FailingFirstChapter.log = []
        with TemporaryDirectory() as folder:
            book = Path(folder) / "book.txt"
            book.write_text(BOOK, encoding="utf-8")
            with patch.object(pipeline, "provider_backend", lambda name, timeout: FailingFirstChapter(timeout)), \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                status = cli(["translate", "--no-auto-glossary", "--parallel", "3", "--edit", str(book)])
        self.assertEqual(status, 1)
        self.assertEqual(sorted(stage for stage, _ in FailingFirstChapter.log), ["translate"] * 3)


class ProgressStreamTests(TestCase):
    def test_a_failure_to_show_progress_counts_no_attempt(self):
        class Never:
            usage = Usage()

            def check(self):
                pass

            def complete(self, *args):
                raise AssertionError("no request may be sent")

        def announce():
            raise BrokenPipeError

        connection = sqlite3.connect(":memory:", check_same_thread=False)
        self.addCleanup(connection.close)
        with patch("ai_translator.pipeline.Codex", lambda timeout: Never()):
            requests = pipeline.Requests(connection, parse_config(""))
            with self.assertRaises(BrokenPipeError):
                requests.run("translate", "p", {"blocks": []}, pipeline.TRANSLATION_SCHEMA, lambda r: r,
                             announce=announce)
        self.assertEqual(connection.execute("SELECT attempts FROM request_budget").fetchone()[0], 0)
        self.assertEqual(requests.calls, 0)


@skipIf(not hasattr(signal, "SIGHUP"), "SIGHUP есть только в POSIX")
class SignalTests(TestCase):
    def test_an_ignored_hangup_stays_ignored(self):
        previous = signal.signal(signal.SIGHUP, signal.SIG_IGN)
        try:
            installed = _install_termination_handlers()
            self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_IGN)
            self.assertNotIn(signal.SIGHUP, installed)
            for number, handler in installed.items():
                signal.signal(number, handler)
        finally:
            signal.signal(signal.SIGHUP, previous)


@skipIf(not hasattr(__import__("os"), "fork") or __import__("os").name == "nt", "flock есть только в POSIX")
class LockTests(TestCase):
    def test_a_folder_without_locks_is_not_called_busy(self):
        import fcntl

        def no_locks(*args):
            raise OSError(errno.ENOLCK, "No locks available")

        with TemporaryDirectory() as folder, patch.object(fcntl, "flock", no_locks):
            with self.assertRaisesRegex(ValueError, "не работают блокировки файлов"):
                with exclusive_lock(Path(folder) / "x.lock", "busy"):
                    pass

    def test_a_held_lock_is_still_called_busy(self):
        import fcntl

        def held(*args):
            raise OSError(errno.EWOULDBLOCK, "Resource temporarily unavailable")

        with TemporaryDirectory() as folder, patch.object(fcntl, "flock", held):
            with self.assertRaisesRegex(ValueError, "^busy$"):
                with exclusive_lock(Path(folder) / "x.lock", "busy"):
                    pass
