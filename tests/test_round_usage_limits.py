"""A spent subscription limit says when it resets and that the run can go on, and quotes nothing else."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline, provider
from ai_translator.cli import main as cli
from ai_translator.provider import AuthenticationError, ClaudeCode, ProviderError, TransientProviderError, Usage, UsageLimit, _codex_failure, _clock_moment


class ResetTimeTests(TestCase):
    def test_codex_names_the_time_of_the_reset(self):
        for said, shown in (
            ("You've hit your usage limit. Upgrade to Pro or try again in 2 hours 13 minutes.",
             "Достигнут лимит Codex. Он сбросится через 2 ч 13 мин."),
            ("You've hit your usage limit. Try again in 3 days, 1 hour and 5 minutes.",
             "Достигнут лимит Codex. Он сбросится через 3 дн 1 ч 5 мин."),
            ("You've hit your usage limit or try again at 3:05 PM.",
             "Достигнут лимит Codex. Время сброса по данным сервиса: 3:05 PM."),
            ("You've hit your usage limit. Try again at Dec 23rd, 2026 5:00 AM.",
             "Достигнут лимит Codex. Время сброса по данным сервиса: Dec 23rd, 2026 5:00 AM."),
            ("Usage limit reached, try again later. Text: 他说3:05", "Достигнут лимит Codex."),
            ("quota exhausted\nresets the private 12 plot", "Достигнут лимит Codex."),
        ):
            with self.subTest(said):
                failure = _codex_failure(said)
                self.assertIsInstance(failure, UsageLimit)
                self.assertEqual(str(failure), shown)

    def test_claude_code_names_the_time_of_the_reset(self):
        moment = datetime(2026, 12, 23, 15, 30).timestamp()
        for said, shown in (
            (f"Claude AI usage limit reached|{int(moment)}", "Достигнут лимит Claude Code. Он сбросится 23.12 в 15:30."),
            ("5-hour limit reached ∙ resets 3pm (Europe/Moscow)",
             "Достигнут лимит Claude Code. Время сброса по данным сервиса: 3pm (Europe/Moscow)."),
            ("You've hit your weekly limit · resets Dec 24 at 10am (America/New_York)",
             "Достигнут лимит Claude Code. Время сброса по данным сервиса: Dec 24 at 10am (America/New_York)."),
            ("You've hit your limit · resets in 45m", "Достигнут лимит Claude Code. Он сбросится через 45 мин."),
        ):
            with self.subTest(said):
                failure = ClaudeCode._failure("", {"result": said})
                self.assertIsInstance(failure, UsageLimit)
                self.assertEqual(str(failure), shown)

    def test_other_failures_are_not_limits(self):
        self.assertIsInstance(ClaudeCode._failure("", {"result": "Invalid API key · Please run /login"}), AuthenticationError)
        self.assertNotIsInstance(ClaudeCode._failure("", {"result": "Something hit your files"}), UsageLimit)


class Limited:
    def __init__(self, timeout, refusals=99, said="Try again in 45 minutes."):
        self.usage = Usage()
        self.left, self.said = refusals, said

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        if self.left:
            self.left -= 1
            raise _codex_failure(f"You've hit your usage limit. {self.said}")
        blocks = json.loads(data)["blocks"]
        return {"translations": [{"id": block["id"], "text": "Он ушёл."} for block in blocks]}


class ClockTests(TestCase):
    def test_a_clock_time_is_the_next_such_moment(self):
        now = datetime(2026, 12, 22, 14, 0, tzinfo=timezone.utc).timestamp()
        for text, shown in (("3pm (UTC)", "2026-12-22 15:00"), ("1:30 PM (UTC)", "2026-12-23 13:30"),
                            ("12am (UTC)", "2026-12-23 00:00"), ("Dec 24 at 10am (UTC)", "2026-12-24 10:00"),
                            ("Jan 2, 9:15 AM (UTC)", "2027-01-02 09:15"), ("Dec 23rd, 2026 5:00 AM (UTC)", "2026-12-23 05:00")):
            with self.subTest(text):
                moment = _clock_moment(text, now)
                self.assertEqual(f"{datetime.fromtimestamp(moment, timezone.utc):%Y-%m-%d %H:%M}", shown)
        self.assertIsNone(_clock_moment("Foo 3, 5pm", now))
        self.assertIsNone(_clock_moment("25:00", now))
        local = datetime.fromtimestamp(_clock_moment("3pm", now))
        self.assertEqual((local.hour, local.minute), (15, 0))


class CommandTests(TestCase):
    def run_book(self, backend, *arguments):
        slept = []
        clock = [datetime(2026, 12, 22, 14, 0).timestamp()]

        def sleep(delay):
            slept.append(delay)
            clock[0] += delay

        with TemporaryDirectory() as directory:
            book = Path(directory, "book.txt")
            book.write_text("他走了。\n", encoding="utf-8")
            stderr = io.StringIO()
            with patch.object(pipeline, "provider_backend", lambda name, timeout: backend), \
                    patch.object(pipeline, "cancellable_sleep", sleep), \
                    patch.object(pipeline, "time", lambda: clock[0]), patch.object(provider, "time", lambda: clock[0]), \
                    redirect_stdout(io.StringIO()), redirect_stderr(stderr):
                status = cli(["translate", "--no-auto-glossary", *arguments, str(book)])
        return status, stderr.getvalue(), sum(slept)

    def test_the_command_says_that_the_work_goes_on_after_the_reset(self):
        status, text, slept = self.run_book(Limited(0))
        self.assertEqual((status, slept), (1, 0))
        self.assertIn("Он сбросится через 45 мин. Готовые ответы сохранены в кеше", text)
        self.assertIn("--wait-for-limit", text)
        self.assertTrue(issubclass(UsageLimit, ProviderError))

    def test_the_run_waits_for_the_reset_when_asked(self):
        status, text, slept = self.run_book(Limited(0, refusals=2), "--wait-for-limit")
        self.assertEqual(status, 0, text)
        self.assertEqual(slept, 2 * (45 * 60 + 60))
        self.assertIn("Жду до 22.12 14:46 и продолжу.", text)

    def test_a_limit_that_never_resets_stops_the_run(self):
        status, text, slept = self.run_book(Limited(0), "--wait-for-limit")
        self.assertEqual((status, slept), (1, 3 * (45 * 60 + 60)))
        self.assertNotIn("--wait-for-limit", text)

    def test_an_unknown_reset_or_a_spent_budget_is_not_waited_for(self):
        self.assertEqual(self.run_book(Limited(0, said="Try again later."), "--wait-for-limit")[::2], (1, 0))
        status, text, slept = self.run_book(Limited(0), "--wait-for-limit", "--max-calls", "1")
        self.assertEqual((status, slept), (3, 0), text)

    def test_a_lost_network_names_the_same_option(self):
        class Offline(Limited):
            def complete(self, *request):
                raise TransientProviderError("Codex потерял связь с сервисом.")

        status, text, slept = self.run_book(Offline(0))
        self.assertEqual(status, 1)
        self.assertIn("запустите снова, и работа продолжится с места остановки. С параметром --wait-for-limit", text)
        status, text, longer = self.run_book(Offline(0), "--wait-for-limit")
        self.assertEqual(status, 1)
        self.assertGreater(longer, slept)
        self.assertNotIn("--wait-for-limit", text)
