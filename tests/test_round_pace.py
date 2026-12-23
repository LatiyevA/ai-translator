"""Round 183: the command line and MCP clients learn how long a stage has left, as the window does."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import cli, pipeline
from ai_translator.pace import Pace, rough_time
from ai_translator.provider import Usage


class PaceTests(TestCase):
    def test_the_estimate_follows_the_steps_that_did_work(self):
        pace = Pace()
        for step in range(1, 6):
            pace.step("Перевод", step, 10, 100.0)
        self.assertIsNone(pace.remaining("Перевод", 10, 100.0))
        pace.step("Перевод", 6, 10, 160.0)
        self.assertEqual(pace.remaining("Перевод", 10, 160.0), 300)
        self.assertEqual(pace.remaining("Перевод", 10, 190.0), 270)
        self.assertEqual(pace.remaining("Перевод", 10, 900.0), 0)
        self.assertIsNone(pace.remaining("Редактура", 10, 190.0))

    def test_a_wait_for_the_limit_is_no_part_of_the_speed(self):
        pace = Pace()
        for step in range(1, 5):
            pace.step("Перевод", step, 10, step * 60.0)
        self.assertEqual(pace.remaining("Перевод", 10, 250.0), 410)
        # Three chapters at once meet one limit and wait for the same moment.
        for now in (250.0, 251.0, 260.0):
            pace.wait(10250.0 - now, now)
        self.assertEqual(pace.remaining("Перевод", 10, 260.0), 410 + 9990)
        self.assertEqual(pace.remaining("Перевод", 10, 10250.0), 410)
        pace.step("Перевод", 5, 10, 10300.0)
        self.assertEqual(pace.remaining("Перевод", 10, 10300.0), 360)

    def test_a_wait_that_ends_sooner(self):
        pace = Pace()
        for step in range(1, 5):
            pace.step("Перевод", step, 10, step * 60.0)
        pace.wait(1000.0, 250.0)
        for step in range(5, 9):
            pace.step("Перевод", step, 10, 300.0 + step)
            self.assertGreaterEqual(pace.remaining("Перевод", 10, 300.0 + step), 0)

    def test_times_are_rough(self):
        self.assertEqual([rough_time(seconds) for seconds in (5, 95, 40 * 60, 100 * 60, 3 * 3600, 26 * 3600)],
                         ["≈ 1 мин", "≈ 2 мин", "≈ 40 мин", "≈ 1,5 ч", "≈ 3 ч", "≈ 26 ч"])


class CommandLineTests(TestCase):
    def test_progress_tells_the_time_left(self):
        clock = [0.0]

        class Backend:
            usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                clock[0] += 600
                return {"translations": [{"id": block["id"], "text": "Он ушёл далеко " + "я" * block["id"]}
                                         for block in json.loads(data)["blocks"]]}

        with TemporaryDirectory() as directory:
            book = Path(directory, "book.txt")
            book.write_text("\n".join("他走" * 150 + f"了{number}步。" for number in "一二三四"), encoding="utf-8")
            config = Path(directory, "small.toml")
            config.write_text("batch_chars = 400\n", encoding="utf-8")
            for arguments in ([], ["--json-events", "--force", "--state", str(Path(directory, "other.sqlite3"))]):
                output, errors = io.StringIO(), io.StringIO()
                with patch.object(pipeline, "provider_backend", lambda *_: Backend()), patch.object(cli, "monotonic", lambda: clock[0]), \
                        redirect_stdout(output), redirect_stderr(errors):
                    self.assertEqual(cli.main(["translate", str(book), "--no-auto-glossary", "--config", str(config), *arguments]) or 0,
                                     0, errors.getvalue())
                if not arguments:
                    self.assertIn("Перевод 1/4\n", errors.getvalue())
                    self.assertIn("Перевод 2/4 · осталось ≈ 30 мин\n", errors.getvalue())
                    self.assertIn("Перевод 4/4 · осталось ≈ 10 мин\n", errors.getvalue())
                else:
                    events = [event for event in map(json.loads, output.getvalue().splitlines()) if event["event"] == "progress"]
                    self.assertEqual([event["message"] for event in events], [f"Перевод {step}/4" for step in range(1, 5)])
                    self.assertEqual([event.get("remaining_seconds") for event in events], [None, 1800, 1200, 600])
