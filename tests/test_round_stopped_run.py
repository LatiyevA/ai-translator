"""Round 165: a stopped translation says how to read the part that is ready."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.provider import Usage


class StoppedRunTests(TestCase):
    def test_the_hint_appears_only_when_something_is_ready(self):
        class Backend:
            usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                return {"translations": [{"id": block["id"], "text": " ".join(["слово"] * 100)}
                                         for block in json.loads(data)["blocks"]]}

        with TemporaryDirectory() as folder:
            book, config = Path(folder) / "book.txt", Path(folder) / "config.toml"
            book.write_text("\n".join(f"第{day}天，" + "他走了很远的路，她在家里等他回来。" * 20 for day in "一二三"), encoding="utf-8")
            config.write_text("batch_chars = 400\n", encoding="utf-8")

            def run(command, *arguments):
                output = io.StringIO()
                with patch.object(pipeline, "provider_backend", lambda *_: Backend()), \
                        redirect_stdout(output), redirect_stderr(output):
                    code = cli([command, "--no-auto-glossary", "--config", str(config), *arguments, str(book)]) or 0
                return code, output.getvalue()

            self.assertNotIn("--partial", run("translate", "--max-calls", "0")[1])
            self.assertNotIn("--partial", run("sample", "--batches", "3", "--max-calls", "1")[1])
            code, output = run("translate", "--max-calls", "1")
            self.assertEqual(code, 3)
            self.assertIn("Готовых пакетов: 2. Готовую часть книги сохранит та же команда с --partial.", output)
            event = json.loads(run("translate", "--max-calls", "0", "--json-events")[1].splitlines()[-1])
            self.assertEqual((event["event"], event["finished"]), ("budget", 2))
            self.assertEqual(run("translate", "--partial")[0], 0)
            book.write_text("\n".join(f"第{number}章 山\n" + "他走了很远的路，她在家里等他回来。" * 20 for number in "一二三"),
                            encoding="utf-8")
            code, output = run("translate", "--parallel", "2", "--max-calls", "2")
            self.assertEqual(code, 3)
            self.assertIn("Готовых пакетов: 2.", output)
            book.write_text("第一天。", encoding="utf-8")
            self.assertNotIn("Готовых пакетов", run("translate", "--force")[1])
