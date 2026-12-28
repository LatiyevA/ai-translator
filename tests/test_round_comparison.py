"""Round 403: a sample beside earlier samples of the same book."""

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
from ai_translator.comparison import Earlier
from ai_translator.provider import Usage


class Backend:
    usage = Usage()
    text = "Он ушёл."

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        return {"translations": [{"id": block["id"], "text": self.text} for block in json.loads(data)["blocks"]]}


class ComparisonTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.book = self.folder / "book.txt"
        self.book.write_text("他走了。\n\n他走得很远。\n", encoding="utf-8")

    def run_cli(self, text, *arguments, code=0, command="sample"):
        output, backend = io.StringIO(), Backend()
        backend.text = text
        with patch.object(pipeline, "provider_backend", lambda *_: backend), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli([command, str(self.book), "--no-auto-glossary", *map(str, arguments)]) or 0, code, output.getvalue())
        return output.getvalue()

    def test_every_sample_has_its_line(self):
        first, second, third = (self.folder / name for name in ("первая.sample.ru.txt", "вторая.txt", "третья.txt"))
        self.run_cli("Он ушёл.", "-o", first)
        self.run_cli("Он пошёл прочь.", "--provider", "claude-code", "--beside", first, "-o", second)
        blocks = second.read_text(encoding="utf-8").strip().split("\n\n")
        self.assertEqual(blocks[0], "他走了。\n[sonnet] Он пошёл прочь.\n[первая] Он ушёл.")
        self.assertEqual(blocks[1].count("\n"), 2)
        # A comparison put beside a third sample keeps its own names.
        events = self.run_cli("Он удалился.", "--provider", "openai-api", "--beside", second, "-o", third, "--json-events", "--sample-pairs")
        block = third.read_text(encoding="utf-8").strip().split("\n\n")[0]
        self.assertRegex(block, r"^他走了。\n\[gpt[^\]]*\] Он удалился\.\n\[sonnet\] Он пошёл прочь\.\n\[первая\] Он ушёл\.$")
        pairs = [json.loads(line) for line in events.splitlines() if '"sample_pair"' in line]
        self.assertEqual(pairs[0]["beside"], ["[sonnet] Он пошёл прочь.\n[первая] Он ушёл."])

    def test_a_table_of_the_book_and_a_sample_from_elsewhere(self):
        table, sample = self.folder / "книга.pairs.csv", self.folder / "чужая.txt"
        self.run_cli("Он ушёл.", "--save-pairs", table, "-o", self.folder / "book.ru.txt", command="translate")
        sample.write_text("\ufeff他走得很远。\r\nОн ушёл далеко.\r\n", encoding="utf-8")
        output = self.run_cli("Он пошёл.", "--provider", "claude-code", "--beside", table, "--beside", sample, "-o", self.folder / "a.txt")
        self.assertIn("В «чужая» нет 1 из 2 абзацев", output)
        self.assertNotIn("«книга»", output)
        self.assertIn("他走得很远。\n[sonnet] Он пошёл.\n[книга] Он ушёл.\n[чужая] Он ушёл далеко.", (self.folder / "a.txt").read_text(encoding="utf-8"))

    def test_a_wrong_file_is_named_before_any_request(self):
        for name, data, message in (("a.pdf", b"", "ждёт пробу TXT"), ("b.txt", "他走".encode("gb18030"), "UTF-8")):
            path = self.folder / name
            path.write_bytes(data)
            self.assertIn(message, self.run_cli("Он ушёл.", "--beside", path, code=1))
        self.assertIn("нет.txt", self.run_cli("Он ушёл.", "--beside", self.folder / "нет.txt", code=1))
        # The sample does not replace the file it is compared with.
        path = self.folder / "проба.txt"
        path.write_text("他走了。\nОн ушёл.\n", encoding="utf-8")
        self.run_cli("Он ушёл.", "--beside", path, "-o", path, "--force", code=1)
        self.assertEqual(path.read_text(encoding="utf-8"), "他走了。\nОн ушёл.\n")

    def test_the_doubtful_paragraphs_of_every_sample_are_counted(self):
        self.book.write_text("他救了我。\n\n桌上放着五本书。\n", encoding="utf-8")
        other = self.folder / "другая.txt"
        other.write_text("他救了我。\nЯ его спас.\n\n桌上放着五本书。\n[а] На столе лежали пять книг.\n[б] На столе лежали четыре книги.\n", encoding="utf-8")
        output = self.run_cli("Он помог.", "--provider", "claude-code", "--beside", other, "-o", self.folder / "a.txt", "--json-events", "--sample-pairs")
        event = next(json.loads(line) for line in output.splitlines() if '"comparison"' in line)
        self.assertEqual([(entry["name"], entry["doubtful"], entry["paragraphs"]) for entry in event["samples"]],
                         [("sonnet", 0, 2), ("другая", 1, 1), ("а", 0, 1), ("б", 1, 1)])

    def test_the_name_of_a_sample(self):
        path = self.folder / "кни[га].sample.ru.txt"
        path.write_text("他走了。\nОн ушёл.\n", encoding="utf-8")
        self.assertEqual(Earlier(path).of("他走了。"), ["[кни га] Он ушёл."])
        self.assertEqual(Earlier(path).of("她走了。"), [])
