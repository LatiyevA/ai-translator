"""Regression tests for the pipeline, CLI and provider fixes of the core review findings."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing, redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf, skipUnless
from unittest.mock import patch

from ai_translator import __version__
from ai_translator.cli import main as cli
from ai_translator.config import Model, parse_config
from ai_translator.formats import Unit
from ai_translator.numerals import equivalent_numeric, numeric_verdict
from ai_translator.pipeline import (
    InvalidAnswer, Piece, Requests, _split, _translate_group, _translations, translate,
)
from ai_translator.proofreading import Proofreading
from ai_translator.provider import (
    CANCELLED, AuthenticationError, ProviderCancelled, ProviderError, Usage, _run_cli, redact_proxy_credentials,
)

PYTHON = sys.executable
SOURCE = str(Path(__file__).resolve().parents[1] / "src")

try:
    import anthropic  # noqa: F401
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_ANTHROPIC") == "1":
        raise
    AnthropicAPI = None
else:
    from ai_translator.anthropic_provider import AnthropicAPI


def piece(text: str) -> Piece:
    return Piece(Unit(text, lambda value: None), text, True, True, 0, 0)


def answer(*texts: str) -> dict:
    return {"translations": [{"id": index, "text": text} for index, text in enumerate(texts, 1)]}


class Scripted:
    """A provider that answers from a function of the payload and records every request."""

    def __init__(self, reply):
        self.reply = reply
        self.usage = Usage()
        self.requests: list[tuple[str, dict]] = []

    def check(self) -> None:
        pass

    def complete(self, model: Model, instructions: str, data: str, schema: dict) -> dict:
        payload = json.loads(data)
        self.requests.append((instructions, payload))
        return self.reply(payload)


def russian(payload: dict) -> dict:
    return {"translations": [{"id": block["id"], "text": "Шёл дождь."} for block in payload["blocks"]]}


class NumeralTests(TestCase):
    def test_common_numeric_forms_are_recognized(self):
        for source, target in (
            ("一、", "1."), ("一、", "1)"), ("（二）", "(2)"), ("五点钟", "5:00"), ("五点钟", "5"),
            ("三点一刻", "3:15"), ("下午三点三刻", "15:45"), ("第三章", "3"), ("第十二回", "12"),
            ("一二三", "1, 2, 3"), ("一二三", "123"), ("一、二、三", "1, 2, 3"), ("百分之五十", "50 %"),
            ("百分之五十", "50%"), ("百分之五点五", "5,5 %"), ("三到五", "3–5"), ("三至五", "3-5"),
            ("十万", "100 000"), ("1998年5月3日", "03.05.1998"),
        ):
            with self.subTest(source=source, target=target):
                self.assertTrue(equivalent_numeric(source, target))

    def test_recognized_forms_with_another_value_are_rejected(self):
        for source, target in (("一、", "2."), ("三点一刻", "3:30"), ("第三章", "4"), ("百分之五十", "5 %"),
                               ("三到五", "3–6"), ("五点钟", "6:00")):
            with self.subTest(source=source, target=target):
                self.assertIs(numeric_verdict(source, target), False)

    def test_unknown_numeric_forms_are_not_judged(self):
        self.assertIsNone(numeric_verdict("七八个", "7–8"))
        self.assertIsNone(numeric_verdict("他们约好五点钟", "5:00"))

    def test_numeric_blocks_are_accepted_and_unknown_forms_only_noted(self):
        group = [piece("一、"), piece("五点钟"), piece("七八个")]
        notes: list = []
        self.assertEqual(_translations(answer("1.", "5:00", "7–8"), group, notes=notes), ["1.", "5:00", "7–8"])
        self.assertEqual([key for key, _ in notes], [3])
        with self.assertRaisesRegex(InvalidAnswer, "Число, дата или время в блоке 2"):
            _translations(answer("1.", "6:00", "7–8"), group)
        # A sentence translated as a bare time is still wrong.
        with self.assertRaisesRegex(InvalidAnswer, "Число, дата или время"):
            _translations(answer("5:00"), [piece("他们约好五点钟。")])

    def test_book_with_numeric_lines_translates_without_a_correction(self):
        def reply(payload):
            known = {"一、": "1.", "五点钟": "5:00", "他们约好五点钟。": "Они договорились на пять часов."}
            return {"translations": [{"id": block["id"], "text": known[block["text"]]} for block in payload["blocks"]]}

        backend = Scripted(reply)
        with TemporaryDirectory() as directory, patch("ai_translator.pipeline.Codex", lambda timeout: backend):
            source = Path(directory) / "book.txt"
            source.write_text("一、\n他们约好五点钟。\n五点钟\n", encoding="utf-8")
            stdout = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
                status = cli(["translate", str(source), "--no-auto-glossary", "--json-events"])
            self.assertEqual(status, 0, stdout.getvalue())
            self.assertEqual(len(backend.requests), 1)
            self.assertEqual((Path(directory) / "book.ru.txt").read_text(encoding="utf-8").split(),
                             ["1.", "Они", "договорились", "на", "пять", "часов.", "5:00"])


class ValidationTests(TestCase):
    STRICT = {"李白": {"ru": "Ли Бай", "forms": ["Ли Бая", "Ли Баю", "Ли Баем", "Ли Бае"]}}

    def test_single_mention_may_become_a_pronoun_when_the_batch_names_the_term(self):
        group = [piece("李白走进来。"), piece("李白说：他不去了，因为天太冷。")]
        result = _translations(answer("Ли Бай вошёл.", "Он сказал, что не пойдёт: слишком холодно."),
                               group, {"李白": "Ли Бай"}, self.STRICT)
        self.assertEqual(result[1], "Он сказал, что не пойдёт: слишком холодно.")
        with self.assertRaisesRegex(InvalidAnswer, "В пакете пропущена форма"):
            _translations(answer("Он вошёл.", "Он сказал, что не пойдёт."), group, {"李白": "Ли Бай"}, self.STRICT)
        # A term repeated inside one block must stay in that block.
        with self.assertRaisesRegex(InvalidAnswer, "В блоке 2 пропущена форма"):
            _translations(answer("Ли Бай вошёл.", "Он сказал, что он не пойдёт."),
                          [group[0], piece("李白说李白不去了。")], {"李白": "Ли Бай"}, self.STRICT)

    def test_split_keeps_overlapping_terms_whole(self):
        text = "天地玄黄宇宙洪荒日月盈昃辰宿列张寒来暑往秋收冬藏闰余成岁律吕调阳云腾致雨露结为霜"[:40]
        first, second = text[0:15], text[12:24]
        parts = list(_split(text, 20, (first, second)))
        self.assertEqual("".join(parts), text)
        edges = [sum(map(len, parts[:index])) for index in range(1, len(parts))]
        for start, end in ((0, 15), (12, 24)):
            self.assertFalse(any(start < edge < end for edge in edges), edges)

    def test_following_context_never_cuts_a_markup_marker(self):
        markers = frozenset({"⟦A1⟧", "⟦A2⟧"})
        text = "门" * 398 + "⟦A1⟧开了⟦A2⟧。"
        groups = [[piece("雨。")], [Piece(Unit(text, lambda value: None, markup_markers=markers), text, True, True, 0, 0)]]
        backend = Scripted(russian)
        with patch("ai_translator.pipeline.Codex", lambda timeout: backend):
            requests = Requests(self.enterContext(closing(sqlite3.connect(":memory:", check_same_thread=False))), parse_config(""))
            _translate_group(requests, groups, 0, {}, False, lambda stage: None, ({}, {}), source_context=False,
                             review_edits=False, repair_review=False, proofreading=None)
        following = backend.requests[0][1]["following"]
        self.assertNotIn("⟦", following)
        self.assertEqual(len(following), 400)

    def test_context_lengths_are_configurable(self):
        self.assertEqual((parse_config("").preceding_chars, parse_config("").following_chars), (700, 400))
        with self.assertRaisesRegex(ValueError, "following_chars"):
            parse_config("following_chars = -1")
        groups = [[piece("雨" * 50 + "。")], [piece("门" * 50 + "。")], [piece("风" * 50 + "。")]]
        backend = Scripted(russian)
        with patch("ai_translator.pipeline.Codex", lambda timeout: backend):
            settings = parse_config("preceding_chars = 20\nfollowing_chars = 10")
            requests = Requests(self.enterContext(closing(sqlite3.connect(":memory:", check_same_thread=False))), settings)
            translate(requests, groups, {}, False, lambda *args: None)
        payloads = [payload for _, payload in backend.requests]
        self.assertEqual(payloads[0]["following"], "门" * 10)
        self.assertEqual(payloads[1]["preceding"], "Шёл дождь.")
        self.assertLessEqual(len(payloads[2]["preceding"]), 20)

    def test_correction_travels_in_the_data_and_keeps_the_cache_key(self):
        answers = [answer("雨。"), answer("Шёл дождь.")]
        backend = Scripted(lambda payload: answers.pop(0))
        with TemporaryDirectory() as directory, patch("ai_translator.pipeline.Codex", lambda timeout: backend):
            database = Path(directory) / "state.sqlite3"
            for _ in range(2):
                with closing(sqlite3.connect(database)) as connection, connection:
                    requests = Requests(connection, parse_config(""))
                    translate(requests, [[piece("雨。")]], {}, False, lambda *args: None)
        (first, first_payload), (second, second_payload) = backend.requests
        self.assertNotIn("rejected", first_payload)
        self.assertIn("оставлен без перевода", second_payload["rejected"])
        # The rejected answer and book text stay out of the system instructions.
        self.assertNotIn("китайском", second)
        self.assertNotIn("雨", second)
        self.assertIn("Предыдущий ответ отклонён", second)
        # The second run is answered from the cache, which the correction did not change.
        self.assertEqual(len(backend.requests), 2)


@skipUnless(os.name == "posix", "Сигналы POSIX")
class CancellationTests(TestCase):
    def tearDown(self):
        CANCELLED.clear()

    def test_cancellation_kills_a_running_provider_at_once(self):
        with TemporaryDirectory() as directory:
            marker = Path(directory) / "pid"
            script = f"import os, time; open({str(marker)!r}, 'w').write(str(os.getpid())); time.sleep(30)"
            failure: list[BaseException] = []

            def call():
                try:
                    _run_cli([PYTHON, "-c", script], provider="test", env=dict(os.environ), timeout=60)
                except BaseException as exc:  # noqa: BLE001 - recorded for the assertion
                    failure.append(exc)

            worker = threading.Thread(target=call)
            worker.start()
            deadline = time.monotonic() + 20
            while not marker.exists() or not marker.read_text():
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.05)
            started = time.monotonic()
            CANCELLED.set()
            worker.join(10)
            self.assertLess(time.monotonic() - started, 3)
            self.assertIsInstance(failure[0], ProviderCancelled)
            pid = int(marker.read_text())
            time.sleep(0.2)
            self.assertFalse(Path(f"/proc/{pid}").exists() and "Z" not in Path(f"/proc/{pid}/stat").read_text().split()[2])

    def test_repeated_interrupt_waits_for_answers_that_already_arrived(self):
        started = threading.Barrier(3)
        release = threading.Event()

        def reply(payload):
            # An HTTP provider cannot always be interrupted, so its answer may still arrive after Ctrl+C.
            started.wait(10)
            release.wait(10)
            return russian(payload)

        backend = Scripted(reply)
        main_thread = threading.main_thread().ident

        def interrupt():
            started.wait(10)
            for _ in range(2):
                signal.pthread_kill(main_thread, signal.SIGINT)
                time.sleep(0.3)
            release.set()

        groups = [[piece("雨。")], [piece("门。")]]
        # Other tests (Qt) may leave SIGINT at its default action, which would end the test process.
        previous = signal.signal(signal.SIGINT, signal.default_int_handler)
        self.addCleanup(signal.signal, signal.SIGINT, previous)
        with TemporaryDirectory() as directory, patch("ai_translator.pipeline.Codex", lambda timeout: backend):
            database = Path(directory) / "state.sqlite3"
            with closing(sqlite3.connect(database, check_same_thread=False)) as connection:
                requests = Requests(connection, parse_config(""))
                helper = threading.Thread(target=interrupt)
                helper.start()
                with self.assertRaises(KeyboardInterrupt):
                    translate(requests, groups, {}, False, lambda *args: None, breaks=frozenset({1}), workers=2)
                helper.join()
                self.assertFalse(CANCELLED.is_set())
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM responses").fetchone(), (2,))
                self.assertEqual(connection.execute("SELECT attempts FROM request_budget").fetchone(), (2,))


def fake_codex(directory: Path, delay: float) -> dict[str, str]:
    """A Codex CLI stand-in that records its PID and answers after ``delay`` seconds."""
    bin_dir = directory / "bin"
    bin_dir.mkdir()
    script = bin_dir / "codex"
    pids = directory / "pids"
    script.write_text(f"""#!{PYTHON}
import json, os, sys, time
if sys.argv[-2:] == ["login", "status"]:
    print("Logged in using ChatGPT")
    sys.exit(0)
payload = json.load(sys.stdin.buffer)
with open({str(pids)!r}, "a") as stream:
    stream.write(f"{{os.getpid()}}\\n")
time.sleep({delay})
response = {{"translations": [{{"id": b["id"], "text": "Шёл дождь."}} for b in payload["blocks"]]}}
print(json.dumps({{"type": "turn.started"}}))
print(json.dumps({{"type": "item.completed", "item": {{"type": "agent_message", "text": json.dumps(response)}}}}))
print(json.dumps({{"type": "turn.completed", "usage": {{"input_tokens": 2, "output_tokens": 1}}}}))
""", encoding="utf-8")
    script.chmod(0o755)
    home = directory / "home"
    home.mkdir()
    return {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "HOME": str(home),
            "PYTHONPATH": SOURCE}


def alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except FileNotFoundError:
        return False


@skipUnless(sys.platform.startswith("linux"), "Процессы проверяются через /proc")
class CliSignalTests(TestCase):
    def run_and_signal(self, number: int) -> tuple[subprocess.CompletedProcess, list[int], float]:
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            environment = fake_codex(directory, 60)
            book = directory / "book.txt"
            book.write_text("第一章\n那天晚上下着大雨。\n第二章\n他看见窗外的雨。\n", encoding="utf-8")
            process = subprocess.Popen(
                [PYTHON, "-m", "ai_translator.cli", "translate", str(book), "--json-events", "--parallel", "2",
                 "--no-auto-glossary"], env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                start_new_session=True)
            pids_file = directory / "pids"
            deadline = time.monotonic() + 30
            while not pids_file.exists() or len(pids_file.read_text().split()) < 2:
                self.assertLess(time.monotonic(), deadline, "Провайдеры не запустились")
                time.sleep(0.05)
            started = time.monotonic()
            process.send_signal(number)
            stdout, stderr = process.communicate(timeout=20)
            elapsed = time.monotonic() - started
            pids = [int(pid) for pid in pids_file.read_text().split()]
            time.sleep(0.2)
            self.assertFalse(any(map(alive, pids)), "Процесс провайдера пережил отмену")
            self.assertFalse((directory / "book.ru.txt").exists())
            return subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr), pids, elapsed

    def check_cancelled(self, number: int) -> None:
        result, _, elapsed = self.run_and_signal(number)
        self.assertEqual(result.returncode, 130, result.stderr.decode())
        self.assertLess(elapsed, 5)
        events = [json.loads(line) for line in result.stdout.decode().splitlines()]
        kinds = [event["event"] for event in events]
        self.assertEqual(kinds[-1], "cancelled")
        self.assertIn("requests", kinds)
        final = [event for event in events if event["event"] == "request_budget" and event.get("phase") == "final"]
        self.assertEqual(final[0]["attempts"], 2)

    def test_ctrl_c_in_parallel_mode_stops_at_once(self):
        self.check_cancelled(signal.SIGINT)

    def test_sigterm_reports_totals_and_exits_like_ctrl_c(self):
        self.check_cancelled(signal.SIGTERM)


class CliTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.backend = Scripted(russian)
        fake = patch("ai_translator.pipeline.Codex", lambda timeout: self.backend)
        fake.start()
        self.addCleanup(fake.stop)

    def invoke(self, *args: str) -> tuple[int, str, str]:
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                status = cli(list(args))
            except SystemExit as exit_:
                status = exit_.code
        return status, stdout.getvalue(), stderr.getvalue()

    def test_book_without_chinese_text_publishes_nothing(self):
        source = self.directory / "english.txt"
        source.write_text("Already in English.\n", encoding="utf-8")
        status, stdout, _ = self.invoke("translate", str(source), "--json-events")
        self.assertEqual(status, 0)
        events = [json.loads(line) for line in stdout.splitlines()]
        self.assertIn("Выходной файл не создан", next(e for e in events if e["event"] == "notice")["message"])
        self.assertNotIn("output", [event["event"] for event in events])
        self.assertFalse((self.directory / "english.ru.txt").exists())
        self.assertEqual(self.backend.requests, [])

    def test_glossary_is_still_written_for_a_book_without_chinese_text(self):
        source = self.directory / "english.txt"
        source.write_text("Already in English.\n", encoding="utf-8")
        given = self.directory / "given.json"
        given.write_text(json.dumps({"李明": {"ru": "Ли Мин"}}, ensure_ascii=False), encoding="utf-8")
        target = self.directory / "terms.json"
        status, stdout, _ = self.invoke("glossary", str(source), "--glossary", str(given), "-o", str(target),
                                        "--json-events")
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["李明"]["ru"], "Ли Мин")
        events = [json.loads(line) for line in stdout.splitlines()]
        self.assertEqual([e["path"] for e in events if e["event"] == "output"], [str(target.resolve())])
        self.assertFalse((self.directory / "english.ru.txt").exists())

        status, _, _ = self.invoke("translate", str(source), "--save-glossary", str(self.directory / "saved.json"))
        self.assertEqual(status, 0)
        self.assertTrue((self.directory / "saved.json").exists())
        self.assertFalse((self.directory / "english.ru.txt").exists())

    def test_option_combinations_exit_with_code_two(self):
        source = self.directory / "book.txt"
        source.write_text("雨。\n", encoding="utf-8")
        for args in (("translate", str(source), "--parallel", "0", "--json-events"),
                     ("sample", str(source), "--json-events", "--sample-versions"),
                     ("inspect", str(source), "--json-events", "--chapter", "1")):
            with self.subTest(args=args):
                status, stdout, _ = self.invoke(*args)
                self.assertEqual(status, 2)
                self.assertEqual(json.loads(stdout)["event"], "usage_error")

    def test_argparse_errors_are_json_events(self):
        source = self.directory / "book.txt"
        status, stdout, stderr = self.invoke("inspect", "--json-events", "--chapter", "abc", str(source))
        self.assertEqual(status, 2)
        event = json.loads(stdout)
        self.assertEqual(event["event"], "usage_error")
        self.assertIn("--chapter", event["message"])
        self.assertIn("использование:", stderr)
        status, stdout, _ = self.invoke("inspect", "--chapter", "abc", str(source))
        self.assertEqual((status, stdout), (2, ""))

    def test_unexpected_exception_becomes_an_internal_error_event(self):
        with patch("ai_translator.cli._run", side_effect=RuntimeError("сбой")):
            status, stdout, stderr = self.invoke("doctor", "--json-events")
        self.assertEqual(status, 1)
        event = json.loads(stdout)
        self.assertEqual((event["event"], event["internal"]), ("error", True))
        self.assertIn("RuntimeError: сбой", event["message"])
        self.assertIn("Traceback", stderr)

    def test_file_errors_are_reported_in_russian(self):
        with patch("ai_translator.cli._run", side_effect=FileNotFoundError(2, "No such file", "glossary.json")):
            status, stdout, _ = self.invoke("doctor", "--json-events")
        self.assertEqual(status, 1)
        self.assertEqual(json.loads(stdout)["message"], "Ошибка: файл или папка не найдены: glossary.json")

    def test_version(self):
        status, stdout, _ = self.invoke("--version")
        self.assertEqual(status, 0)
        self.assertIn(__version__, stdout)


@skipIf(os.name == "nt", "Закрытый канал проверяется на POSIX")
class BrokenPipeTests(TestCase):
    def test_closed_stdout_exits_quietly(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "book.txt"
            source.write_text("雨。\n" * 50, encoding="utf-8")
            reader, writer = os.pipe()
            os.close(reader)
            try:
                result = subprocess.run(
                    [PYTHON, "-m", "ai_translator.cli", "inspect", str(source), "--list-chapters", "--json-events"],
                    stdout=writer, stderr=subprocess.PIPE, env={**os.environ, "PYTHONPATH": SOURCE}, timeout=60)
            finally:
                os.close(writer)
        self.assertEqual(result.returncode, 141)
        self.assertNotIn(b"Traceback", result.stderr)


class ProviderHelperTests(TestCase):
    def test_proxy_credentials_are_hidden(self):
        self.assertEqual(redact_proxy_credentials("via http://user:secret@proxy:8080 failed"),
                         "via http://[скрыто]@proxy:8080 failed")

    @skipUnless(os.name == "posix", "Лаунчер POSIX")
    def test_launcher_refuses_descriptors_that_are_not_pipes(self):
        with TemporaryDirectory() as directory:
            marker = Path(directory) / "ran"
            with open(Path(directory) / "regular", "w") as regular:
                launcher = str(Path(SOURCE) / "ai_translator" / "posix_job.py")
                command = [PYTHON, "-c", f"open({str(marker)!r}, 'w')"]
                result = subprocess.run([PYTHON, "-I", launcher, str(regular.fileno()), str(regular.fileno()),
                                         str(os.getpgid(0)), *command],
                                        pass_fds=(regular.fileno(),), start_new_session=True, capture_output=True,
                                        timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(marker.exists())


def sse(events: list[dict]) -> bytes:
    return b"".join(f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n".encode()
                    for event in events)


def stream_events(blocks: list[dict], usage: dict | None = None, stop_reason: str = "end_turn") -> list[dict]:
    events = [{"type": "message_start", "message": {
        "id": "msg_local", "type": "message", "role": "assistant", "model": "claude-opus-5-5", "content": [],
        "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 1},
    }}]
    for index, block in enumerate(blocks):
        if block["type"] == "text":
            events += [{"type": "content_block_start", "index": index, "content_block": {"type": "text", "text": ""}},
                       {"type": "content_block_delta", "index": index,
                        "delta": {"type": "text_delta", "text": block["text"]}}]
        else:
            events.append({"type": "content_block_start", "index": index, "content_block": block})
        events.append({"type": "content_block_stop", "index": index})
    events += [{"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                "usage": usage or {"output_tokens": 5}},
               {"type": "message_stop"}]
    return events


class MessagesServer:
    def __init__(self, reply):
        self.bodies: list[dict] = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                server.bodies.append(body)
                status, chunks = reply(body)
                self.send_response(status)
                self.send_header("content-type", "text/event-stream" if status == 200 else "application/json")
                self.end_headers()
                try:
                    for chunk in chunks:
                        if isinstance(chunk, float):
                            time.sleep(chunk)
                            continue
                        self.wfile.write(chunk)
                        self.wfile.flush()
                except OSError:
                    pass

            def log_message(self, *args):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()


FALLBACK = {"type": "fallback", "from": {"model": "claude-opus-5-5"}, "to": {"model": "claude-opus-4-8"},
            "trigger": {"type": "refusal", "category": "cyber"}}


@skipIf(AnthropicAPI is None, "Нужно дополнение anthropic")
class AnthropicFixTests(TestCase):
    SCHEMA = {"type": "object", "properties": {"result": {"type": "string"}}, "required": ["result"]}

    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        environment = patch.dict(os.environ, {"ANTHROPIC_API_KEY": "local-test-key", "HOME": home.name,
                                              "XDG_CONFIG_HOME": home.name})
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_BASE_URL"):
            os.environ.pop(name, None)

    def serve(self, reply) -> MessagesServer:
        server = MessagesServer(reply)
        self.addCleanup(server.close)
        os.environ["ANTHROPIC_BASE_URL"] = f"http://127.0.0.1:{server.http.server_port}"
        return server

    def test_missing_profile_is_an_authentication_error_and_event(self):
        del os.environ["ANTHROPIC_API_KEY"]
        os.environ["ANTHROPIC_PROFILE"] = "missing-profile"
        with self.assertRaisesRegex(AuthenticationError, "ant auth login"):
            AnthropicAPI(10)
        stdout = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
            status = cli(["doctor", "--provider", "anthropic-api", "--json-events"])
        self.assertEqual(status, 4)
        self.assertEqual(json.loads(stdout.getvalue())["event"], "authentication")

    def test_unsupported_effort_is_dropped_after_a_400(self):
        def reply(body):
            if "effort" in body["output_config"]:
                error = {"type": "error", "error": {"type": "invalid_request_error",
                                                    "message": "output_config.effort: not supported by this model"}}
                return 400, [json.dumps(error).encode()]
            return 200, [sse(stream_events([{"type": "text", "text": '{"result": "да"}'}]))]

        server = self.serve(reply)
        backend = AnthropicAPI(30)
        model = Model("claude-haiku-4-5", "low")
        self.assertEqual(backend.complete(model, "I", "{}", self.SCHEMA), {"result": "да"})
        self.assertEqual(backend.complete(model, "I", "{}", self.SCHEMA), {"result": "да"})
        # The second request already leaves effort out.
        self.assertEqual(["effort" in body["output_config"] for body in server.bodies], [True, False, False])
        self.assertTrue(all(body["fallbacks"] == "default" for body in server.bodies))

    def test_fallback_answer_replaces_the_partial_output_and_counts_every_attempt(self):
        usage = {"output_tokens": 30, "iterations": [
            {"type": "message", "input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 0,
             "cache_creation_input_tokens": 0},
            {"type": "fallback_message", "model": "claude-opus-4-8", "input_tokens": 120, "output_tokens": 30,
             "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
        ]}
        blocks = [{"type": "text", "text": '{"result": "обр'}, FALLBACK, {"type": "text", "text": '{"result": "целый"}'}]
        self.serve(lambda body: (200, [sse(stream_events(blocks, usage))]))
        backend = AnthropicAPI(30)
        self.assertEqual(backend.complete(Model("claude-opus-5-5", "low"), "I", "{}", self.SCHEMA), {"result": "целый"})
        self.assertEqual((backend.usage.input, backend.usage.output), (220, 50))

    def test_timeout_bounds_the_whole_stream(self):
        events = stream_events([{"type": "text", "text": '{"result": "да"}'}])
        head = sse(events[:3])

        def reply(body):
            # Each chunk arrives within the read timeout, but the stream as a whole takes too long.
            return 200, [head, *([0.4, b": keep-alive\n\n"] * 20), sse(events[3:])]

        self.serve(reply)
        started = time.monotonic()
        with self.assertRaisesRegex(ProviderError, "не ответил за 2 с"):
            AnthropicAPI(2).complete(Model("claude-opus-5-5", "low"), "I", "{}", self.SCHEMA)
        self.assertLess(time.monotonic() - started, 5)

    def test_cancellation_closes_the_stream(self):
        events = stream_events([{"type": "text", "text": '{"result": "да"}'}])
        self.serve(lambda body: (200, [sse(events[:3]), *([0.2, b": keep-alive\n\n"] * 100), sse(events[3:])]))
        timer = threading.Timer(0.5, CANCELLED.set)
        timer.start()
        self.addCleanup(CANCELLED.clear)
        started = time.monotonic()
        with self.assertRaises(ProviderCancelled):
            AnthropicAPI(60).complete(Model("claude-opus-5-5", "low"), "I", "{}", self.SCHEMA)
        self.assertLess(time.monotonic() - started, 5)

    def test_cancellation_does_not_wait_for_a_read_that_closing_cannot_wake(self):
        # On macOS closing the stream from another thread leaves a pending read waiting for the read timeout.
        from anthropic.lib.streaming import BetaMessageStream

        events = stream_events([{"type": "text", "text": '{"result": "да"}'}])
        self.serve(lambda body: (200, [sse(events[:3]), *([0.2, b": keep-alive\n\n"] * 100), sse(events[3:])]))
        timer = threading.Timer(0.5, CANCELLED.set)
        timer.start()
        self.addCleanup(CANCELLED.clear)
        started = time.monotonic()
        with patch.object(BetaMessageStream, "close", lambda stream: None), self.assertRaises(ProviderCancelled):
            AnthropicAPI(60).complete(Model("claude-opus-5-5", "low"), "I", "{}", self.SCHEMA)
        self.assertLess(time.monotonic() - started, 5)


class ProofreadingNoteTests(TestCase):
    def test_unverified_numbers_appear_in_proofreading(self):
        rows: list[dict] = []
        proofreading = Proofreading(rows.append)
        unit = Unit("七八个", lambda value: None)
        group = [Piece(unit, "七八个", True, True, 0, 0, address=(1, 1, 1))]
        backend = Scripted(lambda payload: answer("7–8"))
        with patch("ai_translator.pipeline.Codex", lambda timeout: backend):
            requests = Requests(self.enterContext(closing(sqlite3.connect(":memory:", check_same_thread=False))), parse_config(""))
            translate(requests, [group], {}, False, lambda *args: None, proofreading=proofreading)
        self.assertEqual([(row["stage"], row["status"]) for row in rows], [("translate", "number_changed")])
