"""Regression tests for the correctness fixes of the December 16 review round."""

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
