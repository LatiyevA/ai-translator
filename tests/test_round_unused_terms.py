"""Proofreading names the glossary terms whose rendering the translation does not use."""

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

LINES = {
    "青云门在山顶。": "Секта Синих Облаков стоит на вершине.",
    "他离开了青云门。": "Он покинул секту Синих Облаков.",
    "青云很高。": "Циньюнь высок.",
    "父亲看着青云。": "Отец смотрел на него.",
    "青云笑了。": "Лазурное Облако улыбнулся.",
    "他怕父亲。": "Он боялся отца.",
    "青云没有说话。": "Лазурное Облако промолчал.",
    "父亲叹气。": "Он вздохнул.",
}
# A batch holds at least 400 characters, so each paragraph is made long enough to fill one.
BOOK = {source + "风很大。" * 80: translation + " Дул сильный ветер." * 80 for source, translation in LINES.items()}


class Backend:
    calls = 0

    def __init__(self, *_args):
        self.usage = Usage()

    def complete(self, model, instructions, data, schema):
        type(self).calls += 1
        return {"translations": [{"id": block["id"], "text": BOOK[block["text"]]}
                                 for block in json.loads(data)["blocks"]]}

    def check(self):
        pass


class UnusedTermTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        self.book = self.directory / "book.txt"
        self.book.write_text("\n\n".join(BOOK) + "\n", encoding="utf-8")

    def _items(self, glossary, *arguments):
        terms = self.directory / "terms.json"
        terms.write_text(json.dumps(glossary, ensure_ascii=False), encoding="utf-8")
        config = self.directory / "settings.toml"
        config.write_text("batch_chars = 400\n", encoding="utf-8")
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: Backend()), \
                redirect_stdout(output), redirect_stderr(errors):
            status = cli(["translate", "--no-auto-glossary", "--proofreading", "--json-events", "--force",
                          "--config", str(config), "--glossary", str(terms), *arguments, str(self.book)])
        self.assertEqual(status, 0, output.getvalue()[-900:])
        events = [json.loads(line) for line in output.getvalue().splitlines()]
        return [event for event in events if event["event"] == "proofreading_item"
                and event["status"] == "glossary_unused"]

    def test_a_rendering_that_the_book_does_not_use_is_reported_once(self):
        items = self._items({"青云": "Циньюнь", "青云门": "Секта Синих Облаков", "父亲": "отец"})
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertIn("Термин 青云 в глоссарии переведён как «Циньюнь»", item["reason"])
        self.assertIn("нет в 3 из 4 пакетов", item["reason"])
        self.assertEqual(item["block"], 4)
        self.assertTrue(item["original_excerpt"].startswith("父亲看着青云。"))

    def test_the_glossary_that_the_book_follows_is_not_reported(self):
        self.assertEqual(self._items({"青云": "Лазурное Облако", "青云门": "Секта Синих Облаков", "父亲": "отец"}), [])

    def test_the_report_costs_no_request(self):
        glossary = {"青云": "Циньюнь", "父亲": "отец"}
        self._items(glossary)
        calls = Backend.calls
        self.assertEqual(len(self._items(glossary, "--max-calls", "0")), 1)
        self.assertEqual(Backend.calls, calls)


if __name__ == "__main__":
    from unittest import main
    main()
