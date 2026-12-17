"""Replies that are not the API's own: a redirect, a proxy's page, a proxy asking for a password."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

import test_anthropic_provider as base
from ai_translator.provider import PROXY_AUTH_MESSAGE, ProviderError, proxy_auth_required

AnthropicAPI = base.AnthropicAPI
HTML = b"<html><head><title>Sign in</title></head><body><h1>Corporate gateway</h1></body></html>"


class Server:
    """A local server whose every request gets the same scripted answer."""

    def __init__(self, status: int, headers: dict, payload: bytes = b""):
        self.requests: list[str] = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self):
                server.requests.append(f"{self.command} {self.path}")
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                self.send_response(status)
                for key, value in {"content-length": str(len(payload)), **headers}.items():
                    self.send_header(key, value)
                self.end_headers()
                if self.command != "CONNECT":
                    self.wfile.write(payload)

            do_GET = do_POST = do_CONNECT = _answer

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"


@skipIf(AnthropicAPI is None, "Нужно дополнение anthropic")
class ClaudeAPIRepliesTests(TestCase):
    def environment(self, values: dict):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        patcher = patch.dict(os.environ, {"ANTHROPIC_API_KEY": "local-test-key", "HOME": home.name,
                                          "XDG_CONFIG_HOME": home.name, **values})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
            os.environ.pop(name, None)

    def serve(self, status: int, headers: dict, payload: bytes = b"") -> Server:
        server = Server(status, headers, payload)
        self.addCleanup(server.close)
        return server

    def test_a_redirect_is_reported_and_never_followed(self):
        # Following it would send the book text and the key to whatever host the redirect names.
        target = self.serve(200, {"content-type": "text/event-stream"}, base.message_stream('{"result": "x"}'))
        for status in (307, 302):
            with self.subTest(status=status):
                gateway = self.serve(status, {"location": f"{target.url}/v1/messages"})
                self.environment({"ANTHROPIC_BASE_URL": gateway.url})
                with self.assertRaises(ProviderError) as caught:
                    AnthropicAPI(10).complete(base.MODEL, "I", "{}", base.SCHEMA)
                self.assertEqual(str(caught.exception),
                                 "Claude API перенаправил запрос на 127.0.0.1. Проверьте ANTHROPIC_BASE_URL.")
                with self.assertRaises(ProviderError) as caught:
                    AnthropicAPI(10).check()
                self.assertIn("перенаправил запрос", str(caught.exception))
        self.assertEqual(target.requests, [])

    def test_a_page_that_is_not_an_event_stream_is_refused(self):
        page = self.serve(200, {"content-type": "text/html; charset=utf-8"}, HTML)
        self.environment({"ANTHROPIC_BASE_URL": page.url})
        with self.assertRaises(ProviderError) as caught:
            AnthropicAPI(10).complete(base.MODEL, "I", "{}", base.SCHEMA)
        self.assertEqual(str(caught.exception), "Claude API вернул не поток событий (text/html; charset=utf-8). "
                                                "Проверьте ANTHROPIC_BASE_URL и прокси.")

    def test_markup_of_an_error_page_stays_out_of_the_message(self):
        for status in (502, 418):
            with self.subTest(status=status):
                page = self.serve(status, {"content-type": "text/html"}, HTML)
                self.environment({"ANTHROPIC_BASE_URL": page.url})
                with self.assertRaises(ProviderError) as caught:
                    AnthropicAPI(10).complete(base.MODEL, "I", "{}", base.SCHEMA)
                self.assertEqual(str(caught.exception), f"Claude API HTTP {status}.")

    def test_the_api_own_error_message_is_still_shown(self):
        api = self.serve(*base.error(400, "invalid_request_error"))
        self.environment({"ANTHROPIC_BASE_URL": api.url})
        with self.assertRaises(ProviderError) as caught:
            AnthropicAPI(10).complete(base.MODEL, "I", "{}", base.SCHEMA)
        self.assertEqual(str(caught.exception), "Claude API HTTP 400. invalid_request_error from local server")

    def test_a_proxy_asking_for_a_password_is_named(self):
        proxy = self.serve(407, {"proxy-authenticate": 'Basic realm="corp"'})
        # The address never resolves, so nothing can leave the machine even if the proxy were skipped.
        self.environment({"ANTHROPIC_BASE_URL": "https://claude-api.invalid", "HTTPS_PROXY": proxy.url,
                          "https_proxy": proxy.url, "NO_PROXY": "", "no_proxy": ""})
        for name in ("ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy"):
            os.environ.pop(name, None)
        with self.assertRaises(ProviderError) as caught:
            AnthropicAPI(10).complete(base.MODEL, "I", "{}", base.SCHEMA)
        self.assertEqual(str(caught.exception), PROXY_AUTH_MESSAGE)
        with self.assertRaises(ProviderError) as caught:
            AnthropicAPI(10).check()
        self.assertEqual(str(caught.exception), PROXY_AUTH_MESSAGE)
        self.assertTrue(proxy.requests and all(r.startswith("CONNECT ") for r in proxy.requests))

    def test_proxy_authentication_is_read_from_the_cause_chain(self):
        try:
            try:
                raise OSError("Tunnel connection failed: 407 Proxy Authentication Required")
            except OSError as inner:
                raise ConnectionError("Connection error.") from inner
        except ConnectionError as outer:
            self.assertTrue(proxy_auth_required(outer))
        self.assertFalse(proxy_auth_required(OSError("Connection refused")))
        # A number that merely contains 407 is not a proxy asking for a password.
        self.assertFalse(proxy_auth_required(OSError("port 14070 is closed")))


class OpenAIProxyTests(TestCase):
    def test_a_proxy_asking_for_a_password_is_named(self):
        from ai_translator.config import Model
        from ai_translator.provider import OpenAIAPI

        proxy = Server(407, {"proxy-authenticate": 'Basic realm="corp"'})
        self.addCleanup(proxy.close)
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        # A made-up key: the request stops at the local proxy and could never be billed.
        values = {"OPENAI_API_KEY": "sk-local-test", "HOME": home.name, "XDG_CONFIG_HOME": home.name,
                  "HTTPS_PROXY": proxy.url, "https_proxy": proxy.url, "NO_PROXY": "", "no_proxy": ""}
        with patch.dict(os.environ, values):
            for name in ("ALL_PROXY", "all_proxy"):
                os.environ.pop(name, None)
            with self.assertRaises(ProviderError) as caught:
                OpenAIAPI(10).complete(Model("gpt-5.5", ""), "I", "{}", base.SCHEMA)
        self.assertEqual(str(caught.exception), PROXY_AUTH_MESSAGE)
        self.assertTrue(proxy.requests and all(r.startswith("CONNECT ") for r in proxy.requests))
