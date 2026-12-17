"""Round 58: OpenAI API errors say what to do, the sign-in check names the provider, and the window shows waits."""
import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from email.message import Message
from unittest import TestCase, skipIf
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.provider import (AuthenticationError, ProviderError, TransientProviderError,
                                    _read_openai_response)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from ai_translator.desktop import QApplication, QSettings, Window
    from PySide6.QtCore import QCoreApplication, QEvent
except ImportError:
    if os.environ.get("AI_TRANSLATOR_REQUIRE_QT") == "1":
        raise
    QApplication = None


def _http_error(status, code, message):
    body = json.dumps({"error": {"message": message, "code": code}}).encode()
    return HTTPError("https://api.openai.com/v1/responses", status, "error", Message(), io.BytesIO(body))


class OpenAIErrorTests(TestCase):
    def read(self, status, code, message):
        with patch("ai_translator.provider._api_open", side_effect=_http_error(status, code, message)):
            with self.assertRaises(ProviderError) as caught:
                _read_openai_response(Request("https://api.openai.com/v1/responses"), "sk-test", 5)
        return caught.exception

    def test_each_error_says_what_to_do_and_keeps_the_server_words(self):
        cases = (
            (401, "invalid_api_key", "Incorrect API key provided: sk-test.", AuthenticationError,
             "OpenAI API отклонил ключ. Проверьте OPENAI_API_KEY. (HTTP 401: Incorrect API key provided: [скрыто].)"),
            (429, "insufficient_quota", "You exceeded your current quota.", ProviderError,
             "Исчерпан баланс или лимит расходов OpenAI API."),
            (429, "rate_limit_exceeded", "Rate limit reached.", TransientProviderError,
             "OpenAI API ограничил частоту запросов."),
            (404, "model_not_found", "The model does not exist.", ProviderError,
             "Проверьте имя модели в профиле."),
            (500, None, "", TransientProviderError, "OpenAI API временно не справляется с запросами. (HTTP 500.)"),
        )
        for status, code, message, kind, expected in cases:
            with self.subTest(status=status, code=code):
                error = self.read(status, code, message)
                self.assertIs(type(error), kind)
                self.assertIn(expected, str(error))
                self.assertNotIn("..", str(error))

    def test_an_unserved_region_is_not_a_sign_in_problem(self):
        error = self.read(403, "unsupported_country_region_territory", "Country, region, or territory not supported")
        self.assertIs(type(error), ProviderError)
        self.assertTrue(str(error).startswith("OpenAI API не обслуживает запросы из этой страны или региона."))

    def test_a_long_server_message_is_cut(self):
        error = self.read(400, "bad", "x" * 2000)
        self.assertLess(len(str(error)), 400)


class Backend:
    def __init__(self, timeout):
        pass

    def check(self):
        return None


class DoctorTests(TestCase):
    def test_the_check_names_the_provider_as_people_know_it(self):
        stdout = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: Backend(timeout)), \
                redirect_stdout(stdout), redirect_stderr(io.StringIO()):
            status = cli(["doctor", "--provider", "claude-code"])
        self.assertEqual(status, 0)
        self.assertEqual(stdout.getvalue().strip(), "Вход через Claude Code подтверждён.")

    def test_an_unconfirmed_antigravity_login_says_how_to_sign_in(self):
        class Unconfirmed(Backend):
            def check(self):
                return False

        output = io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda name, timeout: Unconfirmed(timeout)), \
                redirect_stdout(output), redirect_stderr(output):
            status = cli(["doctor", "--provider", "antigravity"])
        self.assertNotEqual(status, 0)
        self.assertIn("Запустите agy и войдите в личный аккаунт Google.", output.getvalue())


@skipIf(QApplication is None, "PySide6 is not installed")
class WindowTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from tempfile import TemporaryDirectory
        folder = self.enterContext(TemporaryDirectory())
        prefs = QSettings(os.path.join(folder, "desktop.ini"), QSettings.Format.IniFormat)
        with patch("ai_translator.desktop.QSettings", return_value=prefs):
            self.window = Window()
        self.addCleanup(self._close)

    def _close(self):
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_a_pause_before_a_retry_shows_in_the_status(self):
        self.window.job_matches_source = True
        self.window._handle_event({"event": "retry", "message": "Повтор запроса через 30 с: HTTP 429"}, "")
        self.assertEqual(self.window.status.text(), "Повтор запроса через 30 с: HTTP 429")

    def test_the_elapsed_time_moves_on_between_progress_events(self):
        window = self.window
        with patch("ai_translator.desktop.monotonic", return_value=100.0):
            window.job_started = 100.0
            window._show_progress(1, 4, "Перевод 1/4", "translate")
        self.assertIn("· 0:00", window.progress.format())
        with patch("ai_translator.desktop.monotonic", return_value=165.0):
            window._refresh_progress_label()
        self.assertIn("· 1:05", window.progress.format())

    def test_a_window_message_names_the_field_not_the_profile_key(self):
        from ai_translator.desktop import window_words
        self.assertEqual(window_words("Ответ обрезан. Уменьшите batch_chars в профиле."),
                         "Ответ обрезан. Уменьшите «Символов в пакете».")
