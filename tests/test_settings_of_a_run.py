"""The model, its reasoning and the style of one run without a profile, and what the bare command says."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import config, pipeline
from ai_translator.cli import main
from ai_translator.mcp_server import Translator, client_words
from ai_translator.names import name_doubts
from ai_translator.provider import Usage


def said(*arguments):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(list(map(str, arguments)))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def chosen(models=(), reasoning=(), style=None, fandom=None, profile=""):
    return config.overridden(config.parse_config(profile), models=list(models), reasoning=list(reasoning), style=style, fandom=fandom)


class SettingsTests(TestCase):
    def test_one_model_for_all_stages_and_another_for_one(self):
        for given in (["sonnet", "edit=opus"], ["edit=opus", "sonnet"], ["edit=opus,sonnet"]):
            with self.subTest(given):
                found = chosen(given, ["translate=high"]).models
                self.assertEqual([found[stage].name for stage in config.STAGES], ["sonnet", "sonnet", "opus", "sonnet"])
                self.assertEqual([found[stage].reasoning for stage in config.STAGES], ["low", "high", "medium", "medium"])

    def test_what_is_not_named_stays_as_in_the_profile(self):
        found = chosen(profile='style = "Живо"\nfandom = "Наруто"\n[edit]\nmodel = "opus"\n', reasoning=["HIGH"])
        self.assertEqual((found.style, found.fandom, found.models["edit"]), ("Живо", "Наруто", config.Model("opus", "high")))
        self.assertEqual(chosen(profile='style = "Живо"\n', style="").style, "")

    def test_a_ready_wish_goes_by_its_name(self):
        self.assertEqual(chosen(style="веб-новелла").style, config.STYLES["Веб-новелла"])
        self.assertEqual(chosen(style="Без канцелярита.").style, "Без канцелярита.")

    def test_mistakes_are_named(self):
        for models, reasoning, words in ((["draft=opus"], [], "этапы называются glossary, translate, edit, review"), (["my model"], [], "--model: "),
                                         ([], ["очень"], "--reasoning: "), (["edit="], [], "--model: ")):
            with self.subTest(models or reasoning), self.assertRaisesRegex(ValueError, words):
                chosen(models, reasoning)


class CommandTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.book = self.folder / "book.txt"
        self.book.write_text("第一章 雪\n\n他走了。\n", encoding="utf-8")

    def test_the_run_takes_them(self):
        code, out, _ = said("inspect", self.book, "--provider", "Claude", "--model", "opus", "--model", "edit=sonnet", "--edit")
        self.assertEqual(code, 0)
        self.assertIn("Claude Code: глоссарий · opus", out)
        self.assertIn("редактура · sonnet", out)
        code, _, err = said("inspect", self.book, "--model", "draft=opus")
        self.assertEqual(code, 2)
        self.assertIn("Ошибка команды: --model draft=opus", err)

    def test_the_model_reads_the_style(self):
        class Backend:
            asked: list = []

            def __init__(self, *_args):
                self.usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                self.asked.append((model, instructions + data))
                return {"translations": [{"id": block["id"], "text": "Он ушёл."} for block in json.loads(data)["blocks"]]}

        def run(*options):
            Backend.asked = []
            with patch.object(pipeline, "provider_backend", Backend):
                code, _, err = said("translate", "--no-auto-glossary", "--force", *options, self.book)
            self.assertEqual(code, 0, err)
            return Backend.asked

        run()
        self.assertEqual(run(), [])
        ((model, text),) = run("--model", "gpt-6-luna", "--style", "Веб-новелла", "--fandom", "Наруто")
        self.assertEqual(model.name, "gpt-6-luna")
        self.assertIn("никакого канцелярита", text)
        self.assertIn("Наруто", text)
        # The same words in the profile find the same answers.
        profile = self.folder / "a.toml"
        profile.write_text(f'fandom = "Наруто"\nstyle = "{config.STYLES["Веб-новелла"]}"\n[translate]\nmodel = "gpt-6-luna"\n', encoding="utf-8")
        self.assertEqual(run("--config", profile), [])

    def test_the_bare_command_tells_where_to_begin(self):
        code, out, err = said()
        self.assertEqual((code, out), (2, ""))
        self.assertIn("С чего начать", err)
        self.assertNotIn("ошибка", err)

    def test_help_is_a_word_too(self):
        self.assertEqual(said("help"), said("--help"))
        self.assertEqual(said("help", "check"), said("check", "--help"))
        self.assertEqual(said("help", "check")[0], 0)

    def test_an_mcp_client_has_them_as_parameters(self):
        tools = Translator()
        with patch.object(tools, "_plan", side_effect=lambda action, arguments: arguments):
            found = tools.estimate(str(self.book), own={"model": "opus", "style": "- Живо", "fandom": None})
        self.assertIn("--model=opus", found)
        self.assertIn("--style=- Живо", found)
        self.assertFalse([word for word in found if word.startswith("--fandom")])
        self.assertEqual(client_words("--reasoning: должен быть"), "reasoning: должен быть")

    def test_a_slip_in_an_option_is_named_without_a_book_too(self):
        self.assertIn("не хватает обязательных аргументов: КНИГА. Неизвестные аргументы: --modle. Может быть, --model?", said("translate", "--edit", "--modle")[2])
        self.assertTrue(said("translate", "--edit")[2].endswith("аргументов: КНИГА\n"))


class NameTests(TestCase):
    def test_a_name_that_lost_a_syllable(self):
        for term, ru, usual in (("张三丰", "Жанг Сан", "Чжан Саньфэн"), ("李美", "Ли Мей", "Ли Мэй")):
            with self.subTest(term):
                self.assertEqual([doubt.second[1] for doubt in name_doubts({term: ru})], [usual])
                self.assertEqual(name_doubts({term: usual}), [])
