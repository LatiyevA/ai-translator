"""Round 39: inspect copies the cache instead of locking it, a stopped lane leaves its retry pause, and a long
Retry-After ends the run instead of three early retries."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import sqlite3
import threading
import time
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import cli as cli_module
from ai_translator.anthropic_provider import _retry_after as anthropic_retry_after
from ai_translator.cli import main as cli
from ai_translator.provider import ProviderError, TransientProviderError, _retry_after, retry_after_seconds

from test_translator import FakeCodex


class RetryAndInspectTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        self.source = self.directory / "Book.txt"
        self.cache = self.directory / ".Book.txt.ai-translator.sqlite3"
        FakeCodex.calls = []
        FakeCodex.stop_after = None
        fake = patch("ai_translator.pipeline.Codex", FakeCodex)
        fake.start()
        self.addCleanup(fake.stop)

    def invoke(self, *args, expected=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            status = cli(list(map(str, args)))
        self.assertEqual(status, expected, stderr.getvalue() or stdout.getvalue())
        return stdout.getvalue(), stderr.getvalue()

    def write_chapters(self, *lines: str) -> None:
        numbers = "一二三四"
        self.source.write_text("".join(f"第{numbers[index]}章\n" + (line * 60 + "\n") * 10
                                       for index, line in enumerate(lines)), encoding="utf-8")

    def test_inspect_lets_a_running_translation_store_its_answers_during_the_replay(self):
        self.source.write_text("哈利来了。", encoding="utf-8")
        self.invoke("translate", self.source, "--no-auto-glossary")
        saved = cli_module.cached_answers
        stored = []

        def cached_answers(db):
            result = saved(db)
            # A translation of the same book stores an answer while the estimate replays the cache.
            writer = sqlite3.connect(self.cache, timeout=0.2)
            try:
                with writer:
                    writer.execute("CREATE TABLE IF NOT EXISTS probe (value TEXT)")
                    writer.execute("INSERT INTO probe VALUES ('answer')")
                stored.append(True)
            except sqlite3.OperationalError as exc:
                stored.append(str(exc))
            finally:
                writer.close()
            return result

        with patch.object(cli_module, "cached_answers", cached_answers):
            output, _ = self.invoke("inspect", self.source, "--no-auto-glossary")
        self.assertEqual(stored, [True])
        self.assertIn("Всё уже переведено: новых запросов не будет", output)

    def test_a_lane_waiting_to_retry_stops_when_another_lane_fails(self):
        self.write_chapters("哈利来了。", "赫敏来了。")
        saved = FakeCodex.complete
        limited = threading.Event()

        def complete(provider, model, instructions, data, schema):
            # The second chapter also carries the tail of the first one as context, so only its blocks count.
            text = "".join(block["text"] for block in json.loads(data).get("blocks", []))
            if "哈利来了" in text:
                limited.set()
                raise TransientProviderError("OpenAI API HTTP 429.", retry_after=60)
            if "赫敏来了" in text:
                limited.wait(10)
                raise ProviderError("тестовый сбой второй главы")
            return saved(provider, model, instructions, data, schema)

        started = time.monotonic()
        with patch.object(FakeCodex, "complete", complete):
            _, log = self.invoke("translate", self.source, "--no-auto-glossary", "--parallel", "2", expected=1)
        # The first lane would otherwise sit out its minute and retry before the run could end.
        self.assertLess(time.monotonic() - started, 10)
        self.assertIn("тестовый сбой второй главы", log)
        self.assertNotIn("HTTP 429", log.split("тестовый сбой второй главы")[-1])

    def test_a_retry_after_longer_than_the_limit_ends_the_run_and_names_the_wait(self):
        self.source.write_text("哈利来了。", encoding="utf-8")
        attempts = []

        def complete(provider, model, instructions, data, schema):
            attempts.append(None)
            raise TransientProviderError("OpenAI API HTTP 429.", retry_after=3 * 3600)

        with patch.object(FakeCodex, "complete", complete), \
                patch("ai_translator.pipeline.cancellable_sleep") as sleep:
            _, log = self.invoke("translate", self.source, "--no-auto-glossary", expected=1)
        self.assertEqual(len(attempts), 1)
        sleep.assert_not_called()
        self.assertIn("не раньше чем через 3 ч", log)

    def test_a_retry_after_within_the_limit_is_still_waited_out(self):
        self.source.write_text("哈利来了。", encoding="utf-8")
        saved = FakeCodex.complete
        failures = [TransientProviderError("OpenAI API HTTP 429.", retry_after=100)]

        def complete(provider, model, instructions, data, schema):
            if failures:
                raise failures.pop(0)
            return saved(provider, model, instructions, data, schema)

        with patch.object(FakeCodex, "complete", complete), \
                patch("ai_translator.pipeline.cancellable_sleep") as sleep:
            self.invoke("translate", self.source, "--no-auto-glossary")
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [100.0])

    def test_retry_after_is_read_as_seconds_or_as_an_http_date(self):
        ahead = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=90), usegmt=True)
        past = format_datetime(datetime.now(timezone.utc) - timedelta(hours=1), usegmt=True)
        self.assertEqual(retry_after_seconds("12"), 12.0)
        self.assertEqual(retry_after_seconds(" 7 "), 7.0)
        self.assertTrue(85 <= retry_after_seconds(ahead) <= 91, retry_after_seconds(ahead))
        self.assertEqual(retry_after_seconds(past), 0.0)
        for value in ("soon", "", "-3", "inf", None, "Mon, 99 Foo 2026 00:00:00 GMT"):
            with self.subTest(value=value):
                self.assertIsNone(retry_after_seconds(value))
        self.assertTrue(85 <= _retry_after({"Retry-After": ahead}) <= 91)
        self.assertTrue(85 <= anthropic_retry_after({"retry-after": ahead}) <= 91)
        self.assertIsNone(_retry_after(None))
