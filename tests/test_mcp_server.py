"""The MCP server: quick tools run the real CLI, background jobs run a stand-in command, and the MCP wiring is
checked through an in-process client when the mcp extra is installed."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import asyncio
import json
import os
import sys
import textwrap
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator.config import DEFAULT_MODELS
from ai_translator.fixes import read_wishes
from ai_translator.mcp_server import PROVIDERS, ServerError, Translator, client_words, failure_message, parse_events
from ai_translator.pairs import write_pairs
from ai_translator.seal import KEY_FILE_ENV

try:
    import mcp  # noqa: F401
except ImportError:
    # CI sets this so a missing extra fails the run instead of silently skipping the wiring tests.
    if os.environ.get("AI_TRANSLATOR_REQUIRE_MCP") == "1":
        raise
    HAS_MCP = False
else:
    HAS_MCP = True

BOOK = "第一章 雨\n窗外下着雨。\n第二章 风\n风很大。\n"

# Stands in for the CLI: the book's file name picks the behaviour, so no provider is ever called.
FAKE_CLI = textwrap.dedent('''
    import json, sys, time
    # -I ignores PYTHONIOENCODING, and a Windows pipe would otherwise take cp1252, as the real CLI avoids too.
    sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    book = args[-1]
    def emit(event, message, **fields):
        print(json.dumps({"event": event, "message": message, **fields}, ensure_ascii=False), flush=True)
    try:
        if book.endswith("fail.txt"):
            emit("authentication", "Войдите в провайдера.")
            sys.exit(4)
        if book.endswith("slow.txt"):
            emit("progress", "перевод 1/9", stage="перевод", current=1, total=9)
            time.sleep(60)
        for index in range(3):
            emit("progress", f"перевод {index + 1}/3", stage="перевод", current=index + 1, total=3)
        if "--sample-pairs" in args:
            for index in range(int(args[args.index("--batches") + 1]) if "--batches" in args else 1):
                emit("sample_pair", "", original="雨", translation="Дождь", **({"index": index} if index else {}))
        if "--proofreading" in args:
            emit("proofreading", "Вычитка: замечаний 1", findings=1)
            emit("proofreading_item", "1/2/1 · Редактура · причина", revision="abc", section=1, block=2, part=1,
                 stage="edit", reason="причина")
        emit("arguments", " ".join(args[:-1]))
        if "-o" in args:
            target = args[args.index("-o") + 1]
            with open(target, "w", encoding="utf-8", newline="\\n") as stream:
                stream.write("Дождь за окном.\\n")
            emit("output", target, path=target, role="book")
        emit("usage", "Токены", input_tokens=10, output_tokens=5, cached_input_tokens=0)
    except KeyboardInterrupt:
        emit("cancelled", "Прервано. Полученные ответы сохранены в кеше.")
        sys.exit(130)
''')


def wait(translator: Translator, job_id: str, timeout: float = 30) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = translator.job_status(job_id)
        if status["state"] != "running":
            return status
        time.sleep(0.05)
    raise AssertionError(f"Задание {job_id} не завершилось: {translator.job_status(job_id)}")


class QuickTools(TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.book = Path(self.folder.name, "rain.txt")
        self.book.write_text(BOOK, encoding="utf-8")
        self.translator = Translator()

    def test_list_chapters_runs_the_cli(self):
        result = self.translator.list_chapters(str(self.book))
        self.assertEqual(result["count"], 2)
        self.assertEqual([chapter["title"] for chapter in result["chapters"]], ["第一章 雨", "第二章 风"])
        self.assertRegex(result["revision"], r"^[0-9a-f]{64}$")

    def test_estimate_returns_the_plan_without_a_provider_call(self):
        result = self.translator.estimate(str(self.book), provider="anthropic-api", edit=True)
        self.assertEqual(result["plan"]["translate"], 1)
        self.assertEqual(result["plan"]["edit"], 1)
        self.assertEqual(result["cache"]["cached_answers"], 0)
        self.assertEqual(result["settings"]["provider"], "anthropic-api")
        # inspect leaves no cache file next to the book.
        self.assertEqual(sorted(path.name for path in Path(self.folder.name).iterdir()), ["rain.txt"])

    def test_cli_errors_reach_the_client(self):
        broken = Path(self.folder.name, "broken.epub")
        broken.write_bytes(b"not a zip")
        with self.assertRaises(ServerError) as caught:
            self.translator.list_chapters(str(broken))
        self.assertTrue(str(caught.exception))

    def test_paths_must_be_absolute_and_exist(self):
        with self.assertRaisesRegex(ServerError, "абсолютный"):
            self.translator.list_chapters("rain.txt")
        with self.assertRaisesRegex(ServerError, "не найден"):
            self.translator.list_chapters(str(Path(self.folder.name, "missing.txt")))

    def test_review_needs_edit(self):
        with self.assertRaisesRegex(ServerError, "edit"):
            self.translator.estimate(str(self.book), review="changes")

    def test_paid_provider_needs_a_request_limit(self):
        for provider in ("anthropic-api", "openai-api"):
            with self.assertRaisesRegex(ServerError, "max_calls"):
                self.translator.start_job("translate", str(self.book), provider)
            with self.assertRaisesRegex(ServerError, "max_calls"):
                self.translator.translate_text("雨", provider)
        with self.assertRaisesRegex(ServerError, "max_calls"):
            self.translator.start_job("translate", str(self.book), "codex", max_calls=0)
        self.assertEqual(self.translator.jobs, {})

    def test_chapters_only_for_a_sample(self):
        with self.assertRaisesRegex(ServerError, "sample"):
            self.translator.start_job("translate", str(self.book), "codex", chapters=["1"])

    def test_failure_message_prefers_the_cli_event(self):
        events = parse_events('noise\n{"event": "progress", "message": "1/2"}\n{"event": "budget", "message": "Лимит."}\n')
        self.assertEqual([event["event"] for event in events], ["progress", "budget"])
        self.assertEqual(failure_message(3, events, "traceback"), "Лимит.")
        self.assertEqual(failure_message(1, [], "first\nlast line\n"), "last line")
        self.assertIn("кодом 9", failure_message(9, [], ""))


    def test_messages_name_the_parameters_of_the_tools(self):
        book = Path(self.folder.name, "book.epub")
        book.write_bytes(b"PK")
        with self.assertRaisesRegex(ServerError, "Ошибка команды: encoding применяется только к TXT"):
            self.translator.list_chapters(str(book), encoding="gb18030")
        self.assertEqual(client_words("Для замены укажите --force."), "Для замены укажите overwrite=true.")
        self.assertEqual(client_words("параметром --encoding, например --encoding=big5hkscs."),
                         "параметром encoding, например encoding=big5hkscs.")
        self.assertEqual(client_words("--start-batch и --batches"), "start_batch и batches")
        for path in ("/книги/--force/x.txt", r"C:\--state\x.txt", "uv sync --locked --extra anthropic", "--stateful"):
            self.assertEqual(client_words(path), path)
        budget = [{"event": "budget", "message": "Исчерпан общий лимит.", "option": "--max-total-calls"}]
        self.assertEqual(failure_message(3, budget), "Исчерпан общий лимит. Параметр: max_total_calls.")

    def test_every_flag_in_a_message_has_a_parameter(self):
        """A new hint in the command line needs a word for MCP clients too."""
        import re

        from ai_translator import mcp_server

        # Kept out: the packaging commands, and flags of tools that MCP clients never call that way.
        known = {"--extra", "--locked", "--replace-existing", "--json-events", "--sample-pairs", "--sample-versions",
                 "--sample-boundaries", "--chapter-revision", "--chapter-file", "--tighten-total-calls", "--for",
                 "--partial", "--save-fixes", "--save-doubts", "--doubts-of", "--help"}
        folder = Path(mcp_server.__file__).parent
        for name in ("pipeline", "publication", "formats", "cli", "anthropic_provider", "errors", "config"):
            for line in (folder / f"{name}.py").read_text(encoding="utf-8").splitlines():
                if re.search("[а-яё]", line) and "help=" not in line:
                    for flag in re.findall(r"--[a-z][a-z-]+", line):
                        with self.subTest(f"{name}: {flag}"):
                            self.assertTrue(flag in mcp_server._PARAMETERS or flag in known, line)


class GlossaryFiles(TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name, "canon.json")

    def test_update_creates_merges_and_removes(self):
        result = Translator.update_glossary(str(self.path), {"哈利": "Гарри", "赫敏": {"ru": "Гермиона", "forms": ["Гермионы"]}})
        self.assertEqual(result["count"], 2)
        Translator.update_glossary(str(self.path), {"罗恩": "Рон"}, ["哈利"])
        read = Translator.read_glossary(str(self.path))
        self.assertEqual(read["entries"], {"赫敏": {"ru": "Гермиона", "forms": ["Гермионы"]}, "罗恩": "Рон"})
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), read["entries"])

    def test_invalid_entry_leaves_the_file_unchanged(self):
        Translator.update_glossary(str(self.path), {"哈利": "Гарри"})
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ServerError, "не сохранён"):
            Translator.update_glossary(str(self.path), {"赫敏": {"ru": "Гермиона", "colour": "red"}})
        with self.assertRaisesRegex(ServerError, "нет терминов"):
            Translator.update_glossary(str(self.path), remove=["罗恩"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(sorted(path.name for path in Path(self.folder.name).iterdir()), ["canon.json"])


    def test_parallel_updates_keep_every_term(self):
        import threading

        terms = [chr(0x4E00 + index) + "人" for index in range(24)]
        threads = [threading.Thread(target=Translator.update_glossary, args=(str(self.path), {term: f"Имя{index}"}))
                   for index, term in enumerate(terms)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(Translator.read_glossary(str(self.path))["entries"]), sorted(terms))

    def test_duplicates_are_refused_and_the_mode_and_link_are_kept(self):
        self.path.write_text('{"哈利": "Гарри", "哈利": "Хари"}', encoding="utf-8")
        with self.assertRaisesRegex(ServerError, "повторяется"):
            Translator.update_glossary(str(self.path), {"罗恩": "Рон"})
        self.path.write_text('{"哈利": "Гарри"}', encoding="utf-8")
        os.chmod(self.path, 0o644)
        link = Path(self.folder.name, "link.json")
        try:
            link.symlink_to(self.path)
        except OSError:
            link = self.path
        Translator.update_glossary(str(link), {"罗恩": "Рон"})
        self.assertEqual(len(json.loads(self.path.read_text(encoding="utf-8"))), 2)
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o644)
            self.assertTrue(link.is_symlink())

    def test_a_folder_is_named_in_the_error(self):
        folder = Path(self.folder.name, "dir.json")
        folder.mkdir()
        with self.assertRaisesRegex(ServerError, "папка"):
            Translator.update_glossary(str(folder), {"罗恩": "Рон"})


class BackgroundJobs(TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        fake = Path(self.folder.name, "fake_cli.py")
        fake.write_text(FAKE_CLI, encoding="utf-8")
        self.translator = Translator(command=lambda arguments: [sys.executable, "-I", str(fake), *arguments])
        self.addCleanup(self.translator.shutdown, 5)

    def book(self, name: str) -> str:
        path = Path(self.folder.name, name)
        path.write_text(BOOK, encoding="utf-8")
        return str(path)

    def test_finished_job_reports_progress_outputs_and_usage(self):
        output = str(Path(self.folder.name, "rain.ru.txt"))
        started = self.translator.start_job("translate", self.book("rain.txt"), "codex", output=output, edit=True)
        self.assertIn(started["state"], ("running", "done"))
        status = wait(self.translator, started["job_id"])
        self.assertEqual(status["state"], "done")
        self.assertEqual(status["progress"], {"stage": "перевод", "current": 3, "total": 3})
        self.assertEqual(status["outputs"], [{"path": output, "role": "book"}])
        self.assertEqual(status["usage"]["output_tokens"], 5)
        self.assertEqual(Path(output).read_text(encoding="utf-8"), "Дождь за окном.\n")
        later = self.translator.job_status(started["job_id"], since=status["next_since"] - 1)
        self.assertEqual(len(later["messages"]), 1)
        self.assertEqual(self.translator.list_jobs()["jobs"][0]["job_id"], started["job_id"])

    def test_sample_job_returns_pairs(self):
        started = self.translator.start_job("sample", self.book("rain.txt"), "claude-code", chapters=["2"])
        status = wait(self.translator, started["job_id"])
        self.assertEqual(status["sample_pairs"], [{"original": "雨", "translation": "Дождь"}])

    def test_long_samples_come_in_pages(self):
        job = self.translator.start_job("sample", self.book("rain.txt"), "codex", batches=120)["job_id"]
        first = wait(self.translator, job)
        self.assertEqual((first["sample_pairs_total"], len(first["sample_pairs"]), first["next_rows_since"]), (120, 50, 50))
        last = self.translator.job_status(job, rows_since=100)
        self.assertEqual([pair["index"] for pair in last["sample_pairs"]], list(range(100, 120)))
        self.assertNotIn("next_rows_since", last)

    def test_proofreading_drafts_and_the_total_limit_reach_the_cli(self):
        status = wait(self.translator, self.translator.start_job(
            "translate", self.book("rain.txt"), "codex", edit=True, proofreading=True, retry_kept_drafts=True,
            max_total_calls=-1)["job_id"])
        self.assertEqual(status["proofreading"], {"findings": 1})
        self.assertEqual(status["proofreading_items"], [
            {"section": 1, "block": 2, "part": 1, "stage": "edit", "reason": "причина"}])
        command = next(entry["message"] for entry in status["messages"] if entry["event"] == "arguments")
        for flag in ("--proofreading", "--retry-kept-drafts", "--max-total-calls -1"):
            self.assertIn(flag, command)
        self.assertNotIn("proofreading_item", {entry["event"] for entry in status["messages"]})

    def test_a_list_of_fixes_needs_no_file_of_the_client(self):
        lists = []
        launch = self.translator._launch

        def look(*arguments, **options):
            command = arguments[3]
            lists.append(Path(command[command.index("--fix-file") + 1]))
            self.assertEqual(command[-2:], ["--", self.book("rain.txt")])
            lists.append(read_wishes(lists[0]))
            return launch(*arguments, **options)

        with patch.object(self.translator, "_launch", look):
            wait(self.translator, self.translator.start_job("translate", self.book("rain.txt"), "codex", overwrite=True, fixes=[
                {"phrase": "雨停了。", "remark": "Мягче.\nКороче."}, {"phrase": "Он ушёл => далеко", "text": "Он вышел."}, {"phrase": "天亮了。"}])["job_id"])
        path, wishes = lists
        self.assertEqual([(wish.phrase.split(), wish.remark, wish.text) for wish in wishes],
                         [(["雨停了。"], "Мягче. Короче.", None), (["Он", "ушёл", "далеко"], "", "Он вышел."), (["天亮了。"], "", None)])
        self.assertFalse(path.parent.exists())
        book = self.book("rain.txt")
        for wrong, words in (({"fixes": [{"remark": "Мягче"}]}, "Исправление 1"), ({"fixes": [{"phrase": "а", "remark": "б", "text": "в"}]}, "одно из двух"),
                             ({"fixes": [{"phrase": "а", "other": "б"}]}, "Исправление 1"), ({"fixes": [{"phrase": "а"}], "fix": "б"}, "без fix"),
                             ({"fixes": [{"phrase": "а"}], "action": "sample"}, "action=translate")):
            with self.subTest(wrong), self.assertRaisesRegex(ServerError, words):
                self.translator.start_job(**{"action": "translate", "book": book, "provider": "codex", **wrong})

    def test_names_are_replaced_in_the_book(self):
        status = wait(self.translator, self.translator.start_job("translate", self.book("rain.txt"), "codex", overwrite=True,
                                                                 rename={"Чен Вей": "Чэнь Вэй", "Ван": ""})["job_id"])
        command = next(entry["message"] for entry in status["messages"] if entry["event"] == "arguments")
        self.assertIn("--rename=Чен Вей=Чэнь Вэй --rename=Ван= ", command)
        for wrong in ({"action": "sample"}, {"fixes": [{"phrase": "а"}]}):
            with self.subTest(wrong), self.assertRaisesRegex(ServerError, "отдельно от fixes|action=translate"):
                self.translator.start_job(**{"action": "translate", "book": self.book("rain.txt"), "provider": "codex", "rename": {"а": "б"}, **wrong})

    def test_the_names_of_a_series_reach_the_cli(self):
        series = str(Path(self.folder.name, "серия.json").resolve())
        status = wait(self.translator, self.translator.start_job("translate", self.book("rain.txt"), "codex", series=series)["job_id"])
        command = next(entry["message"] for entry in status["messages"] if entry["event"] == "arguments")
        self.assertIn(f"--series {series}", command)
        with self.assertRaisesRegex(ServerError, "абсолютный путь"):
            self.translator.start_job("translate", self.book("rain.txt"), "codex", series="серия.json")

    def test_one_kind_of_proofreading_rows(self):
        job_id = self.translator.start_job("translate", self.book("rain.txt"), "codex")["job_id"]
        wait(self.translator, job_id)
        rows = [{"block": number, "status": status, "attention": attention} for number, (status, attention) in enumerate(
            [("changed_unreviewed", False), ("gender_changes", True), ("latin_left", True)] * 40)]
        self.translator.jobs[job_id].findings = rows
        for kind, wanted in ((None, rows), ("attention", [row for row in rows if row["attention"]]),
                             ("gender_changes", [row for row in rows if row["status"] == "gender_changes"])):
            with self.subTest(kind):
                found, since = [], 0
                while since is not None:
                    page = self.translator.job_status(job_id, rows_since=since, rows_kind=kind)
                    self.assertEqual(page["proofreading_items_total"], len(wanted))
                    found += page["proofreading_items"]
                    since = page.get("next_rows_since")
                self.assertEqual(found, wanted)
        self.assertNotIn("proofreading_items", self.translator.job_status(job_id, rows_kind="draft_kept"))
        with self.assertRaisesRegex(ServerError, "rows_kind принимает attention"):
            self.translator.job_status(job_id, rows_kind="gender")

    def test_new_parameters_are_checked_first(self):
        book = self.book("rain.txt")
        for wrong, words in (({"proofreading": True, "action": "glossary"}, "proofreading"),
                             ({"retry_kept_drafts": True}, "edit=true"), ({"max_total_calls": -2}, "max_total_calls")):
            with self.subTest(wrong), self.assertRaisesRegex(ServerError, words):
                self.translator.start_job(**{"action": "translate", "book": book, "provider": "codex", **wrong})
        self.assertEqual(self.translator.jobs, {})

    def test_failed_job_keeps_the_cli_message(self):
        status = wait(self.translator, self.translator.start_job("translate", self.book("fail.txt"), "codex")["job_id"])
        self.assertEqual(status["state"], "failed")
        self.assertEqual(status["exit_code"], 4)
        self.assertEqual(status["error"], "Войдите в провайдера.")

    def test_cancel_stops_the_job_and_a_second_job_on_the_book_waits(self):
        book = self.book("slow.txt")
        started = self.translator.start_job("translate", book, "codex")
        deadline = time.monotonic() + 30
        while "progress" not in self.translator.job_status(started["job_id"]) and time.monotonic() < deadline:
            time.sleep(0.05)
        with self.assertRaisesRegex(ServerError, "уже идёт"):
            self.translator.start_job("translate", book, "codex")
        self.translator.cancel_job(started["job_id"])
        status = wait(self.translator, started["job_id"])
        self.assertEqual(status["state"], "cancelled")
        self.assertTrue(status["cancel_requested"])
        self.assertTrue(status["error"])

    def test_text_job_returns_the_translation_and_removes_its_folder(self):
        started = self.translator.translate_text("窗外下着雨。", "antigravity")
        status = wait(self.translator, started["job_id"])
        self.assertEqual(status["state"], "done")
        self.assertEqual(status["text"], "Дождь за окном.\n")
        self.assertNotIn("book", status)
        folder = self.translator.jobs[started["job_id"]].temp_dir
        self.assertFalse(folder.exists())

    def test_shutdown_stops_running_jobs(self):
        started = self.translator.start_job("translate", self.book("slow.txt"), "codex")
        self.translator.shutdown(10)
        self.assertEqual(wait(self.translator, started["job_id"], 15)["state"], "cancelled")

    def test_unknown_job(self):
        with self.assertRaisesRegex(ServerError, "не найдено"):
            self.translator.job_status("nope")


# The real command line with a stand-in model, which answers every request at once.
STAND_IN_MODEL = textwrap.dedent('''
    import json, sys
    sys.path.insert(0, sys.argv.pop(1))
    from ai_translator import cli, pipeline
    from ai_translator.provider import Usage

    class Backend:
        def __init__(self):
            self.usage = Usage()
        def check(self):
            pass
        def complete(self, model, instructions, data, schema):
            blocks = json.loads(data)["blocks"]
            return {"translations": [{"id": block["id"], "text": "За окном шёл дождь."} for block in blocks]}

    pipeline.provider_backend = lambda name, timeout: Backend()
    sys.exit(cli.main(sys.argv[1:]))
''')


class Passages(TestCase):
    TEXT = "窗外下着雨。"

    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        stand_in = Path(self.folder.name, "stand_in.py")
        stand_in.write_text(STAND_IN_MODEL, encoding="utf-8")
        source = str(Path(__file__).resolve().parents[1] / "src")
        key = patch.dict(os.environ, {KEY_FILE_ENV: str(Path(self.folder.name, "keys", "cache-key"))})
        key.start()
        self.addCleanup(key.stop)
        self.passages = Path(self.folder.name, "keys", "passages")
        self.translator = Translator(command=lambda arguments: [sys.executable, str(stand_in), source, *arguments])
        self.addCleanup(self.translator.shutdown, 5)

    def test_a_stopped_passage_goes_on_from_its_answers(self):
        before = self.translator.estimate_text(self.TEXT, "openai-api", edit=True)
        self.assertEqual((before["action"], before["cache"]["cached_answers"]), ("text", 0))
        self.assertFalse(self.passages.exists())
        # One request pays for the translation; the limit stops the run before the edit.
        stopped = self.translator.translate_text(self.TEXT, "openai-api", edit=True, max_calls=1)
        self.assertEqual(wait(self.translator, stopped["job_id"])["state"], "failed")
        self.assertEqual(len(list(self.passages.iterdir())), 1)
        between = self.translator.estimate_text(self.TEXT, "openai-api", edit=True)
        self.assertEqual(between["cache"]["cached_answers"], 1)
        finished = wait(self.translator, self.translator.translate_text(
            self.TEXT, "openai-api", edit=True, max_calls=1)["job_id"])
        self.assertEqual(finished["state"], "done", finished)
        self.assertEqual(finished["text"], "За окном шёл дождь.")
        self.assertEqual(list(self.passages.iterdir()), [])

    def test_the_finished_part_of_a_book_is_saved(self):
        book = Path(self.folder.name, "book.txt")
        book.write_text("".join(name * 2300 + "。\n" for name in "雨风雪"), encoding="utf-8")
        with self.assertRaisesRegex(ServerError, "нет готовых пакетов"):
            self.translator.save_partial(str(book), "openai-api", auto_glossary=False)
        with patch("ai_translator.mcp_server.QUICK_TIMEOUT", 60):
            job = self.translator.start_job("translate", str(book), "openai-api", auto_glossary=False, max_calls=1)
            wait(self.translator, job["job_id"])
            saved = self.translator.save_partial(str(book), "openai-api", auto_glossary=False)
        self.assertEqual({**saved, "path": Path(saved["path"]).name}, {"path": "book.part.ru.txt", "finished": 1, "batches": 3})
        book.write_text("窗外下着雨吗？\n窗外下着雨。\n", encoding="utf-8")
        wait(self.translator, self.translator.start_job("translate", str(book), "openai-api", auto_glossary=False, max_calls=1)["job_id"])
        with patch("ai_translator.mcp_server.QUICK_TIMEOUT", 60):
            saved = self.translator.save_partial(str(book), "openai-api", auto_glossary=False, overwrite=True, proofreading=True)
        self.assertEqual((saved["proofreading"]["doubts"], saved["proofreading_items_total"]), (1, 1), saved)
        self.assertEqual(saved["proofreading_items"][0]["original_excerpt"], "窗外下着雨吗？")

    def test_the_book_is_read_beside_its_original(self):
        book, table = Path(self.folder.name, "book.txt"), Path(self.folder.name, "table.csv")
        book.write_text("雨。\n" * 60 + "雪。\n", encoding="utf-8")
        started = self.translator.start_job("translate", str(book), "openai-api", auto_glossary=False, max_calls=1, save_pairs=str(table))
        self.assertEqual({output["role"] for output in wait(self.translator, started["job_id"])["outputs"]}, {"result", "pairs"})
        page = Translator.read_pairs(str(table))
        self.assertEqual((page["total"], len(page["pairs"]), page["next_since"]), (61, 50, 50))
        self.assertEqual(page["pairs"][1], {"number": 2, "chapter": "", "original": "雨。", "translation": "За окном шёл дождь.", "phrase": "雨。 #2"})
        other = Path(self.folder.name, "other.csv")
        write_pairs(other, iter([("", "雨。", "За окном шёл дождь."), ("", "雨。", "Лило."), ("", "雪。", "Шёл снег.")]))
        self.assertEqual([(row["number"], row["other"]) for row in Translator.read_pairs(str(table), other=str(other))["pairs"]],
                         [(2, "Лило."), (61, "Шёл снег.")])
        rest = Translator.read_pairs(str(table), since=page["next_since"])
        self.assertEqual((rest["pairs"][-1]["number"], rest["next_since"]), (61, None))
        found = Translator.read_pairs(str(table), find="雪")
        self.assertEqual([row["number"] for row in found["pairs"]], [61])
        with self.assertRaisesRegex(ServerError, "укажите слова"):
            Translator.read_pairs(str(table), find="…")
        with self.assertRaisesRegex(ServerError, "не таблица"):
            Translator.read_pairs(str(book))
        with self.assertRaisesRegex(ServerError, "только у книги"):
            self.translator.start_job("sample", str(book), "openai-api", max_calls=1, save_pairs=str(table))
        with patch("ai_translator.mcp_server.QUICK_TIMEOUT", 60):
            saved = self.translator.save_partial(str(book), "openai-api", auto_glossary=False, save_pairs=str(table), overwrite=True)
        self.assertEqual((Path(saved["path"]).name, Path(saved["pairs"]).name), ("book.part.ru.txt", "table.csv"))

    def test_line_ends_of_a_passage_are_kept(self):
        started = self.translator.translate_text("窗外下着雨。\r\n窗外下着雨。\r\n", "codex")
        self.assertEqual(wait(self.translator, started["job_id"])["text"], "За окном шёл дождь.\r\nЗа окном шёл дождь.\r\n")

    def test_passages_nobody_came_back_to_are_removed(self):
        for name, days in (("old", 40), ("recent", 5)):
            folder = self.passages / name
            folder.mkdir(parents=True)
            text = folder / "passage.txt"
            text.write_text("雨", encoding="utf-8")
            moment = time.time() - days * 24 * 60 * 60
            for path in (text, folder):
                os.utime(path, (moment, moment))
        wait(self.translator, self.translator.translate_text(self.TEXT, "codex")["job_id"])
        self.assertEqual([path.name for path in self.passages.iterdir()], ["recent"])

    def test_a_folder_that_cannot_be_made_is_a_server_error(self):
        self.passages.parent.mkdir()
        self.passages.write_text("файл", encoding="utf-8")
        with self.assertRaisesRegex(ServerError, "сохранить отрывок"):
            self.translator.translate_text(self.TEXT, "codex")

    def test_broken_characters_are_refused(self):
        with self.assertRaisesRegex(ServerError, "суррогат"):
            self.translator.translate_text("雨\ud800", "codex")


@skipIf(not HAS_MCP, "нет дополнения mcp")
class Wiring(TestCase):
    def test_tools_are_listed_and_errors_keep_their_text(self):
        from mcp import Client

        from ai_translator.mcp_server import build_server

        async def scenario():
            with TemporaryDirectory() as folder:
                book = Path(folder, "rain.txt")
                book.write_text(BOOK, encoding="utf-8")
                async with Client(build_server()) as client:
                    tools = {tool.name: tool for tool in (await client.list_tools()).tools}
                    chapters = await client.call_tool("list_chapters", {"book": str(book)})
                    relative = await client.call_tool("list_chapters", {"book": "rain.txt"})
                    paid = await client.call_tool("start_job", {"action": "translate", "book": str(book),
                                                                "provider": "anthropic-api"})
                    return tools, chapters, relative, paid

        tools, chapters, relative, paid = asyncio.run(scenario())
        self.assertEqual(set(tools), {"check_provider", "list_chapters", "estimate", "estimate_text", "save_partial", "save_fixes", "join_chapters", "unite_books", "check_translation",
                                      "start_job", "translate_text", "job_status", "list_jobs", "cancel_job", "read_pairs", "read_glossary", "update_glossary"})
        self.assertEqual(tools["start_job"].input_schema["properties"]["provider"]["enum"], list(PROVIDERS))
        self.assertTrue(tools["estimate"].annotations.read_only_hint)
        self.assertFalse(chapters.is_error)
        self.assertEqual(json.loads(chapters.content[0].text)["count"], 2)
        self.assertTrue(relative.is_error)
        self.assertIn("абсолютный", relative.content[0].text)
        self.assertTrue(paid.is_error)
        self.assertIn("max_calls", paid.content[0].text)

    def test_provider_list_matches_the_config(self):
        self.assertEqual(PROVIDERS, tuple(DEFAULT_MODELS))


class SmallFixes(TestCase):
    def test_chapter_numbers_may_be_integers(self):
        from ai_translator.mcp_server import _chapter_arguments

        self.assertEqual(_chapter_arguments([2, "3@abc"]), ["--chapter", "2", "--chapter", "3@abc"])
