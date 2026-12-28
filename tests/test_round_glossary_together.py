"""One request looks for the names of several batches."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import threading
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.provider import ProviderRefusal, Usage

NAMES = "甲乙丙丁戊己庚"
RUSSIAN = dict(zip(NAMES, "абвгдеж"))


class Backend:
    """Names the people of the text; ``broken`` and ``refused`` spoil a request with these characters."""

    def __init__(self, broken="", refused="", longest=99):
        self.usage, self.broken, self.refused, self.longest = Usage(), broken, refused, longest
        self.asked: list[str] = []
        self.lock = threading.Lock()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        blocks = json.loads(data)["blocks"]
        if "entries" not in schema["properties"]:
            return {"translations": [{"id": block["id"], "text": f"Господин {RUSSIAN[block['text'][0]]} дома."} for block in blocks]}
        people = "".join(block["text"][0] for block in blocks)
        with self.lock:
            self.asked.append(people)
        if set(people) & set(self.refused):
            raise ProviderRefusal("Провайдер отказался.")
        if set(people) & set(self.broken) or len(people) > self.longest:
            return {"entries": "нет"}
        return {"entries": [{"zh": f"{name}君", "ru": f"Господин {RUSSIAN[name]}"} for name in people]}


class TogetherTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.book = self.folder / "book.txt"
        self.book.write_text("\n\n".join(f"{name}君在家。" + "。" * 390 for name in NAMES) + "\n", encoding="utf-8")
        (self.folder / "settings.toml").write_text("batch_chars = 400\n", encoding="utf-8")

    def run_cli(self, backend, command="glossary", *arguments, code=0):
        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: backend), redirect_stdout(output), redirect_stderr(output):
            extra = () if command == "inspect" else ("--force",)
            self.assertEqual(cli([command, "--config", str(self.folder / "settings.toml"), *extra, *arguments, str(self.book)]) or 0, code, output.getvalue())
        return output.getvalue()

    def terms(self):
        return json.loads((self.folder / "book.glossary.json").read_text(encoding="utf-8"))

    def test_three_batches_in_one_request(self):
        for parallel in ("1", "3"):
            backend = Backend()
            self.run_cli(backend, "glossary", "--parallel", parallel, "--state", str(self.folder / f"{parallel}.sqlite3"))
            self.assertEqual(["甲乙丙", "丁戊己", "庚"], sorted(backend.asked, key=lambda people: NAMES.index(people[0])))
            self.assertEqual({f"{name}君": f"Господин {RUSSIAN[name]}" for name in NAMES}, self.terms())
        plan = self.run_cli(Backend(), "inspect", "--for", "glossary", "--state", str(self.folder / "new.sqlite3"))
        self.assertIn("(глоссарий: 3)", plan)

    def test_a_book_begun_batch_by_batch_goes_on_so(self):
        with patch.object(pipeline, "GLOSSARY_BATCHES", 1):
            self.run_cli(Backend(), "glossary", "--max-calls", "4", code=3)
        backend = Backend()
        text = self.run_cli(backend)
        self.assertEqual(["戊", "己", "庚"], backend.asked)
        self.assertIn("из кеша: 4", text)

    def test_a_sample_of_one_batch_changes_nothing(self):
        self.run_cli(Backend(), "sample")
        backend = Backend()
        self.run_cli(backend)
        self.assertEqual(["甲乙丙", "丁戊己", "庚"], backend.asked)

    def test_the_parts_are_asked_when_the_whole_brings_nothing(self):
        backend = Backend(broken="戊")
        text = self.run_cli(backend)
        self.assertEqual(["甲乙丙", "丁戊己", "丁戊己", "丁", "戊", "戊", "己", "庚"], backend.asked)
        self.assertEqual(1, text.count("Термины не собраны."), text)
        self.assertIn("Пакет 5 из 7", text)
        self.assertEqual([f"{name}君" for name in NAMES if name != "戊"], list(self.terms()))
        backend = Backend()
        self.run_cli(backend)
        self.assertEqual([], backend.asked)

    def test_a_refusal_names_the_batch(self):
        backend = Backend(refused="己")
        text = self.run_cli(backend, code=1)
        self.assertEqual(["甲乙丙", "丁戊己", "丁", "戊", "己"], backend.asked)
        self.assertIn("Пакет 6 из 7", text)
        backend = Backend(refused="己")
        self.run_cli(backend, code=1)
        self.assertEqual(["己"], backend.asked)

    def test_a_model_that_never_answers_stops_the_run(self):
        backend = Backend(broken=NAMES)
        text = self.run_cli(backend, code=1)
        self.assertEqual(["甲乙丙"] * 2 + ["甲", "甲", "乙", "乙", "丙", "丙"], backend.asked)
        self.assertIn("в 3 пакетах подряд", text)
        backend = Backend()
        self.run_cli(backend)
        self.assertEqual(["丙", "丁戊己", "庚"], backend.asked)
