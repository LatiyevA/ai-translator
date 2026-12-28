"""Regression tests for the correctness fixes of the December 16 review round."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest import TestCase

from ai_translator.config import MAX_TIMEOUT, parse_config
from ai_translator.formats import Unit
from ai_translator.numerals import numeric_verdict
from ai_translator.pipeline import InvalidAnswer, Piece, _entries, _translations, _wait_for_lanes
from ai_translator.provider import _TRANSIENT_HTTP


def piece(text: str) -> Piece:
    return Piece(Unit(text, lambda value: None), text, True, True, 0, 0)


def answer(*texts: str) -> dict:
    return {"translations": [{"id": index, "text": text} for index, text in enumerate(texts, 1)]}


class ParallelCancelTests(TestCase):
    def test_waiting_for_lanes_skips_chapters_cancelled_in_the_queue(self):
        release = Event()
        pool = ThreadPoolExecutor(max_workers=1)
        running = pool.submit(release.wait, 5)
        queued = [pool.submit(time.sleep, 0) for _ in range(3)]
        started = time.monotonic()
        threading_release = ThreadPoolExecutor(max_workers=1)
        threading_release.submit(lambda: (time.sleep(0.2), release.set()))
        _wait_for_lanes(pool, [running, *queued])
        threading_release.shutdown()
        self.assertLess(time.monotonic() - started, 3)
        self.assertTrue(all(future.cancelled() for future in queued))

    def test_waiting_returns_when_every_lane_was_cancelled_before_starting(self):
        blocker = ThreadPoolExecutor(max_workers=1)
        gate = Event()
        blocker.submit(gate.wait, 5)
        pool = ThreadPoolExecutor(max_workers=1)
        pool.submit(gate.wait, 5)
        queued = [pool.submit(time.sleep, 0) for _ in range(2)]
        pool.shutdown(wait=False, cancel_futures=True)
        gate.set()
        _wait_for_lanes(pool, queued)
        blocker.shutdown()
        self.assertTrue(all(future.cancelled() for future in queued))


class ValidationTests(TestCase):
    def test_latin_text_from_the_original_may_stay(self):
        group = [piece("他在纸上写下：Never give up on your dreams."),
                 piece("屏幕上显示着：Connection lost, please try again later.")]
        result = _translations(answer("Он написал на бумаге: Never give up on your dreams.",
                                      "На экране светилось: Connection lost, please try again later."), group)
        self.assertEqual(len(result), 2)

    def test_the_kept_quote_alone_is_not_a_translation(self):
        with self.assertRaisesRegex(InvalidAnswer, "ожидается связный русский текст"):
            _translations(answer("Never give up on your dreams."), [piece("他在纸上写下：Never give up on your dreams.")])

    def test_an_answer_in_english_is_still_rejected(self):
        with self.assertRaisesRegex(InvalidAnswer, "ожидается связный русский текст"):
            _translations(answer("He wrote on the paper: never give up."), [piece("他在纸上写下：永远不要放弃梦想。")])

    def test_late_night_hours_count_from_noon(self):
        self.assertIs(numeric_verdict("夜里十一点", "23:00"), True)
        self.assertIs(numeric_verdict("夜里十一点", "11:00"), False)
        self.assertIs(numeric_verdict("半夜十点", "22:00"), True)
        self.assertIs(numeric_verdict("半夜两点", "02:00"), True)
        self.assertIs(numeric_verdict("半夜十二点", "00:00"), True)
        self.assertIs(numeric_verdict("凌晨三点", "03:00"), True)

    def test_glossary_forms_with_chinese_or_rambling_text_are_left_out(self):
        source = ["白小飞看着王林。", "白小飞走了。"]
        response = {"entries": [{"zh": "白小飞", "ru": "Бай 小飞"}, {"zh": "王林", "ru": "Ван Линь " * 40}]}
        self.assertEqual(_entries(response, source, {}), {})
        response = {"entries": [{"zh": "白小飞", "ru": "Бай Сяофэй"}]}
        self.assertEqual(_entries(response, source, {}), {"白小飞": "Бай Сяофэй"})


class LimitTests(TestCase):
    def test_timeout_has_an_upper_bound(self):
        self.assertEqual(parse_config(f"timeout = {MAX_TIMEOUT}\n").timeout, MAX_TIMEOUT)
        with self.assertRaisesRegex(ValueError, "timeout должен быть целым числом от 1 до"):
            parse_config(f"timeout = {MAX_TIMEOUT + 1}\n")

    def test_gateway_timeouts_are_not_resent(self):
        self.assertNotIn(504, _TRANSIENT_HTTP)
        self.assertIn(503, _TRANSIENT_HTTP)


class WatchdogTests(TestCase):
    def test_a_stream_that_opens_after_the_request_was_abandoned_is_closed(self):
        try:
            from ai_translator.anthropic_provider import _Watchdog
        except ImportError:
            self.skipTest("anthropic is not installed")

        class Stream:
            closed = False

            def close(self):
                self.closed = True

        watchdog = _Watchdog(30)
        watchdog.stop()
        stream = Stream()
        watchdog.watch(stream)
        self.assertTrue(stream.closed)


class RussianMessageTests(TestCase):
    """Parser, codec and stage errors reach the user in Russian, with the file and position."""

    def setUp(self):
        from tempfile import TemporaryDirectory
        self._directory = TemporaryDirectory()
        self.directory = __import__("pathlib").Path(self._directory.name)

    def tearDown(self):
        self._directory.cleanup()

    def run_cli(self, *args) -> tuple[int, str]:
        import io
        from contextlib import redirect_stderr, redirect_stdout

        from ai_translator.cli import main as cli
        stderr = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
            status = cli([str(arg) for arg in args])
        return status, stderr.getvalue()

    def assert_russian(self, message: str):
        import re
        self.assertNotRegex(message, r"(?i)\b(expecting|invalid value|codec|mismatch|document is empty|line \d)")
        self.assertTrue(re.search("[А-Яа-я]", message), message)

    def test_broken_glossary_profile_and_map_name_the_file(self):
        book = self.directory / "book.txt"
        book.write_text("第一章\n雨。\n", encoding="utf-8")
        glossary = self.directory / "glossary.json"
        glossary.write_text("{oops", encoding="utf-8")
        status, log = self.run_cli("inspect", book, "--glossary", glossary, "--no-auto-glossary")
        self.assertEqual(status, 1)
        self.assertIn(str(glossary), log)
        self.assertIn("не является корректным JSON (строка 1, столбец 2)", log)
        profile = self.directory / "profile.toml"
        profile.write_text("timeout = = 3\n", encoding="utf-8")
        status, log = self.run_cli("inspect", book, "--config", profile, "--no-auto-glossary")
        self.assertEqual(status, 1)
        self.assertIn(f"профиль {profile}: ошибка синтаксиса TOML (строка 1", log)
        self.assert_russian(log)

    def test_txt_encoding_errors_are_russian(self):
        book = self.directory / "book.txt"
        book.write_bytes("第一章\n雨。\n".encode("utf-8"))
        for encoding, expected in (("nonsense", "Неизвестная кодировка: nonsense"),
                                   ("hex", "не является текстовой кодировкой"),
                                   ("ascii", "Файл не читается в кодировке ascii")):
            with self.subTest(encoding=encoding):
                status, log = self.run_cli("inspect", book, "--encoding", encoding, "--no-auto-glossary")
                self.assertEqual(status, 1)
                self.assertIn(expected, log)
                self.assert_russian(log)

    def test_gbk_option_reads_gb18030_only_characters(self):
        from ai_translator.txt_reading import read_txt_document
        book = self.directory / "book.txt"
        book.write_bytes("第一章\n𠀀雨。\n".encode("gb18030"))
        document = read_txt_document(book, "gbk")
        self.assertIn("𠀀雨。\n", document.lines)
        self.assertEqual(document.encoding, "gbk")

    def test_malformed_fb2_reports_line_and_column(self):
        for content, expected in ((b"", "файл пуст"),
                                  (b"<FictionBook><body><p>\xe9\x9b\xa8</section></FictionBook>",
                                   "открывающий и закрывающий теги не совпадают")):
            book = self.directory / "book.fb2"
            book.write_bytes(content)
            with self.subTest(content=content[:20]):
                status, log = self.run_cli("inspect", book, "--no-auto-glossary")
                self.assertEqual(status, 1)
                self.assertIn("Не удалось разобрать FB2", log)
                self.assertIn(expected, log)
                self.assert_russian(log)

    def test_stage_names_and_limits_are_described_in_russian(self):
        from ai_translator.pipeline import STAGE_NAMES
        self.assertEqual(STAGE_NAMES["review"], "сверка")

    def test_xml_errors_tell_an_undeclared_prefix_from_an_unknown_entity(self):
        from lxml import etree

        from ai_translator.errors import xml_error
        for markup, expected in ((b"<a><x:b/></a>", "префикс пространства имён"),
                                 (b"<a>&nbsp;</a>", "именованная сущность")):
            with self.subTest(markup=markup):
                with self.assertRaises(etree.XMLSyntaxError) as caught:
                    etree.fromstring(markup)
                self.assertIn(expected, xml_error(caught.exception))
