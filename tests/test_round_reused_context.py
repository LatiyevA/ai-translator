"""One changed batch does not make the rest of the book paid for again: only the Russian text before it differs."""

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
from ai_translator.provider import InvalidStructuredOutput, Usage

NAMES = {"哈利": "Гарри", "赫敏": "Гермиона", "罗恩": "Рон", "海格": "Хагрид"}


class Backend:
    def __init__(self, *, bad_edit=""):
        self.usage = Usage()
        self.bad_edit = bad_edit
        self.asked: list[str] = []

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        blocks = payload["blocks"]
        name = next(name for name in NAMES if name in blocks[0]["text"])
        stage = "edit" if "draft" in payload else "translate"
        self.asked.append(f"{stage} {name}")
        if stage == "edit" and name == self.bad_edit:
            raise InvalidStructuredOutput("Ответ повреждён.")
        verb = "ушёл" if stage == "translate" else "удалился"
        return {"translations": [{"id": block["id"], "text": f"{payload['glossary'].get(name, NAMES[name])} {verb}."}
                                 for block in blocks]}


class ReusedContextTests(TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.directory = Path(self.folder.name)
        self.book = self.directory / "book.txt"
        # Each paragraph fills a batch of its own.
        self.book.write_text("".join(f"{name}走了{'。' * 390}\n" for name in NAMES), encoding="utf-8")
        self.config = self.directory / "config.toml"
        self.config.write_text("batch_chars = 400\n", encoding="utf-8")
        self.glossary = self.directory / "canon.json"
        self.set_glossary(**{"哈利": "Гарри"})
        self.output = self.directory / "book.ru.txt"

    def set_glossary(self, **terms):
        self.glossary.write_text(json.dumps(terms, ensure_ascii=False), encoding="utf-8")

    def run_cli(self, *arguments, backend=None, command="translate"):
        backend = backend or Backend()
        text = io.StringIO()
        force = ["--force"] if command == "translate" else []
        with patch.object(pipeline, "provider_backend", lambda name, timeout: backend), \
                redirect_stdout(text), redirect_stderr(text):
            status = cli([command, "--no-auto-glossary", "--config", str(self.config), "--glossary", str(self.glossary),
                          *force, *arguments, str(self.book)])
        self.assertEqual(status, 0, text.getvalue())
        return backend.asked, text.getvalue()

    def test_a_changed_name_asks_only_for_its_own_batch(self):
        self.assertEqual(len(self.run_cli("--edit")[0]), 8)
        self.set_glossary(**{"哈利": "Харри"})
        self.assertIn("до первого нового запроса: 0", self.run_cli("--edit", command="inspect")[1])
        self.assertEqual(self.run_cli("--edit")[0], ["translate 哈利", "edit 哈利"])
        self.assertEqual(self.output.read_text(encoding="utf-8").splitlines(),
                         ["Харри удалился.", "Гермиона удалился.", "Рон удалился.", "Хагрид удалился."])
        # The reused answers now belong to the new context too, so the next run is an ordinary replay.
        self.assertEqual(self.run_cli("--edit", "--fresh-context")[0], [])
        self.assertIn("Всё уже переведено: новых запросов не будет", self.run_cli("--edit", command="inspect")[1])

    def test_a_fresh_context_is_asked_for_when_wanted(self):
        self.run_cli()
        self.set_glossary(**{"哈利": "Харри"})
        self.assertEqual(self.run_cli("--fresh-context")[0], [f"translate {name}" for name in NAMES])

    def test_another_length_of_the_context_is_a_new_request(self):
        self.run_cli()
        self.config.write_text("batch_chars = 400\npreceding_chars = 10\n", encoding="utf-8")
        self.assertEqual(self.run_cli()[0], ["translate 赫敏", "translate 罗恩", "translate 海格"])

    def test_a_kept_draft_is_reused_and_can_still_be_retried(self):
        asked, text = self.run_cli("--edit", backend=Backend(bad_edit="罗恩"))
        self.assertIn("сохранён черновой перевод", text)
        self.set_glossary(**{"哈利": "Харри"})
        asked, text = self.run_cli("--edit")
        self.assertEqual(asked, ["translate 哈利", "edit 哈利"])
        self.assertIn("сохранён черновой перевод", text)
        self.assertEqual(self.run_cli("--edit", "--retry-kept-drafts")[0], ["edit 罗恩"])

    def test_a_cache_from_an_older_version_learns_its_contexts_from_a_replay(self):
        self.run_cli()
        with closing(sqlite3.connect(self.directory / ".book.txt.ai-translator.sqlite3")) as db:
            db.execute("DROP TABLE response_contexts")
        self.assertEqual(self.run_cli()[0], [])
        self.set_glossary(**{"哈利": "Харри"})
        self.assertEqual(self.run_cli()[0], ["translate 哈利"])

    def test_an_answer_marked_by_another_computer_is_not_borrowed(self):
        self.run_cli()
        with closing(sqlite3.connect(self.directory / ".book.txt.ai-translator.sqlite3")) as db:
            db.execute("UPDATE response_seals SET mac = 'x'")
            db.commit()
        self.set_glossary(**{"哈利": "Харри"})
        self.assertEqual(len(self.run_cli()[0]), 4)
