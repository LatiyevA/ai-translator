"""What a run with an API key costs, and a limit in dollars."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.anthropic_provider import _usage
from ai_translator.cli import main as cli
from ai_translator.config import DEFAULT_MODELS, parse_config
from ai_translator.prices import PAID_PROVIDERS, PRICES, Price, Tokens, cost, dollars
from ai_translator.provider import Usage


class PriceTests(TestCase):
    def test_every_default_model_has_a_price(self):
        for provider in PAID_PROVIDERS:
            self.assertLessEqual(set(DEFAULT_MODELS[provider]), set(PRICES))

    def test_cost(self):
        used = Tokens(input=1_000_000, cached_input=400_000, written=200_000, output=100_000)
        # 400 000 plain at $4, 400 000 read at $0.2, 200 000 written at $5 and 100 000 of answers at $20.
        self.assertAlmostEqual(cost({"claude-opus-5-5": used}, {}), 1.6 + 0.08 + 1 + 2)
        self.assertAlmostEqual(cost({"own": used}, {"own": Price(1, 0, 0)}), 0.65)
        self.assertIsNone(cost({"unknown": used}, {}))
        self.assertEqual([dollars(value) for value in (0.00042, 0.374, 12.4, 1250.2)], ["$0,0004", "$0,37", "$12,40", "$1250"])

    def test_tokens_are_counted_by_model(self):
        usage = Usage()
        usage.add({"input_tokens": 10, "output_tokens": 2, "input_tokens_details": {"cached_tokens": 4}}, "a")
        usage.add({"input_tokens": 1, "output_tokens": True}, "a")
        usage.add(_usage(SimpleNamespace(input_tokens=5, cache_read_input_tokens=7, cache_creation_input_tokens=3, output_tokens=1, iterations=None)), "b")
        usage.add("broken", "c")
        self.assertEqual(usage.by_model, {"a": Tokens(11, 4, 0, 2, 2), "b": Tokens(15, 7, 3, 1, 1)})
        self.assertEqual((usage.input, usage.cached_input, usage.output), (26, 11, 3))

    def test_a_profile_gives_prices(self):
        settings = parse_config('[prices."m"]\ninput = 2\noutput = 10.5\n')
        self.assertEqual(settings.prices, {"m": Price(2, 2, 10.5)})
        for content in ('prices = 3', '[prices."m"]\ninput = 2\n', '[prices."m"]\ninput = 2\noutput = -1\n', '[prices."m"]\ninput = 2\noutput = nan\n',
                        '[prices."m"]\ninput = 2\noutput = true\n', '[prices."m"]\ninput = 2\noutput = 1\nother = 1\n'):
            with self.subTest(content), self.assertRaisesRegex(ValueError, "prices"):
                parse_config(content)


class Backend:
    """Every answer costs a dollar by the prices of OpenAI for gpt-6.1-terra."""

    def __init__(self):
        self.usage = Usage()

    def check(self):
        pass

    def complete(self, model, instructions, data, schema):
        self.usage.add({"input_tokens": 500_000, "output_tokens": 100_000}, model.name)
        blocks = json.loads(data)["blocks"]
        return {"translations": [{"id": block["id"], "text": "Он ушёл далеко."} for block in blocks]}


class CostOfARunTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.book = self.folder / "book.txt"
        self.book.write_text("\n".join(f"第{number}章 雪\n他走了很远很远的路。\n" for number in range(1, 7)), encoding="utf-8")
        self.enterContext(patch.object(pipeline, "provider_backend", lambda *_: Backend()))

    def run_cli(self, *arguments):
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = cli([arguments[0], "--no-auto-glossary", *arguments[1:], str(self.book)])
        return code or 0, output.getvalue() + errors.getvalue()

    def test_the_cost_is_told(self):
        profile = self.folder / "p.toml"
        profile.write_text('provider = "openai-api"\nbatch_chars = 400\n', encoding="utf-8")
        code, text = self.run_cli("translate", "--config", str(profile))
        self.assertEqual(code, 0, text)
        self.assertRegex(text, r"Это примерно \$\d+,00 по ценам на \d\d\.\d\d\.\d{4}\.")
        code, text = self.run_cli("sample", "--config", str(profile), "--chapter", "2", "--force", "--state", str(self.folder / "other.sqlite"))
        self.assertRegex(text, r"на выходе, около \$\d+,\d\d\. Проба охватила")
        # A subscription takes no money for a request.
        code, text = self.run_cli("translate", "--provider", "codex", "--force")
        self.assertNotIn("$", text)

    def test_a_run_stops_at_its_limit_and_goes_on(self):
        arguments = ("translate", "--provider", "openai-api", "--max-cost", "0.5")
        with patch.object(pipeline, "RETRY_DELAYS", (0,)):
            code, text = self.run_cli(*arguments, "--edit")
        self.assertEqual(code, 3, text)
        self.assertIn("Запросы этого запуска стоили примерно $1,00", text)
        self.assertIn("--max-cost", text)
        code, text = self.run_cli(*arguments)
        self.assertEqual(code, 0, text)
        self.assertIn("Запросов к модели: 0.", text)

    def test_the_runs_of_a_book_are_added_up(self):
        profile = self.folder / "p.toml"
        profile.write_text('provider = "openai-api"\n', encoding="utf-8")
        arguments = ("--config", str(profile))
        self.assertNotIn("прежними запусками", self.run_cli("translate", *arguments)[1])
        text = self.run_cli("translate", *arguments, "--force", "--edit")[1]
        self.assertIn("Это примерно $2,00", text)
        self.assertIn("Вместе с прежними запусками книга обошлась примерно в $3,00.", text)
        # Nothing asked, nothing told.
        self.assertNotIn("$", self.run_cli("translate", *arguments, "--force", "--edit")[1])
        code, text = self.run_cli("translate", *arguments, "--force", "--edit", "--fix", "Он ушёл далеко. #2", "--max-cost", "1")
        self.assertEqual(code, 0, text)
        self.assertRegex(text, r"Запросов к модели: 1\. Ответов из кеша: 0\. Примерно \$2,00\.")

    def test_the_plan_tells_the_price_after_a_trial(self):
        self.book.write_text("\n".join(f"第{number}章 雪\n" + "他走了很远很远的路。" * 30 + "\n" for number in range(1, 7)), encoding="utf-8")
        profile = self.folder / "p.toml"
        profile.write_text('provider = "openai-api"\nbatch_chars = 400\n', encoding="utf-8")
        arguments = ("--config", str(profile))
        self.assertNotIn("обойдутся", self.run_cli("inspect", *arguments)[1])
        self.run_cli("sample", *arguments, "--batches", "1")
        text = self.run_cli("inspect", *arguments)[1]
        self.assertRegex(text, r"Новые запросы обойдутся примерно в \$[1-9][0-9]*,00")
        # Nothing is known yet about the price of editing by another model.
        self.assertNotIn("обойдутся", self.run_cli("inspect", *arguments, "--edit")[1])
        self.run_cli("translate", *arguments)
        self.assertNotIn("обойдутся", self.run_cli("inspect", *arguments)[1])

    def test_a_list_of_fixes_shares_one_limit(self):
        self.run_cli("translate", "--provider", "openai-api")
        wishes = self.folder / "fixes.txt"
        wishes.write_text("Он ушёл далеко. #1 => короче\nОн ушёл далеко. #3 => короче\nОн ушёл далеко. #5 => короче\n", encoding="utf-8")
        code, text = self.run_cli("translate", "--provider", "openai-api", "--force", "--fix-file", str(wishes), "--max-cost", "1.5")
        self.assertEqual(code, 3, text)
        self.assertIn("Запросов к модели: 2.", text)
        self.assertIn("стоили примерно $2,00", text)

    def test_a_limit_needs_a_price(self):
        for arguments, words in ((("--provider", "codex", "--max-cost", "5"), "openai-api и anthropic-api"), (("--provider", "openai-api", "--max-cost", "0"), "больше нуля"),
                                 (("--provider", "openai-api", "--max-cost", "nan"), "больше нуля")):
            with self.subTest(words):
                code, text = self.run_cli("translate", *arguments)
                self.assertEqual(code, 2)
                self.assertIn(words, text)
        profile = self.folder / "p.toml"
        profile.write_text('provider = "openai-api"\n[translate]\nmodel = "new-model"\n', encoding="utf-8")
        self.assertIn("Цена модели new-model неизвестна", self.run_cli("translate", "--config", str(profile), "--max-cost", "5")[1])
        profile.write_text(profile.read_text(encoding="utf-8") + '[prices."new-model"]\ninput = 1\noutput = 5\n', encoding="utf-8")
        code, text = self.run_cli("translate", "--config", str(profile), "--max-cost", "5")
        self.assertEqual(code, 0, text)
        self.assertIn("$1,00 по ценам из профиля", text)
