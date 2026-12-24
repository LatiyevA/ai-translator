"""Contract tests for the Claude API provider against a local server speaking the Messages streaming protocol.

The real Anthropic SDK builds each request and parses each stream; only the server is local.
"""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import os
import threading
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch

from ai_translator.cli import main as cli
from ai_translator.config import Model
from ai_translator.formats import read_book
from ai_translator.pipeline import batches
from ai_translator.provider import (
    AnswerTooLong, AuthenticationError, InvalidStructuredOutput, ProviderError, ProviderRefusal, TransientProviderError,
)

try:
    import anthropic  # noqa: F401
except ImportError:
    # CI sets this so a missing extra fails the run instead of silently skipping the provider tests.
    if os.environ.get("AI_TRANSLATOR_REQUIRE_ANTHROPIC") == "1":
        raise
    AnthropicAPI = None
else:
    from ai_translator.anthropic_provider import FALLBACK_BETA, MAX_TOKENS, AnthropicAPI

MODEL = Model("claude-opus-5-5", "low")
SCHEMA = {"type": "object", "properties": {"result": {"type": "string"}}, "required": ["result"],
          "additionalProperties": False}


def sse(events: list[dict]) -> bytes:
    return b"".join(f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n".encode()
                    for event in events)


def message_stream(text: str, stop_reason: str = "end_turn", *, cut_after_start: bool = False) -> bytes:
    start = {"type": "message_start", "message": {
        "id": "msg_local", "type": "message", "role": "assistant", "model": "claude-opus-5-5", "content": [],
        "stop_reason": None, "stop_sequence": None,
        "usage": {"input_tokens": 30, "output_tokens": 1, "cache_read_input_tokens": 20,
                  "cache_creation_input_tokens": 5},
    }}
    if cut_after_start:
        return sse([start, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}])
    return sse([
        start,
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None},
         "usage": {"output_tokens": 12}},
        {"type": "message_stop"},
    ])


class LocalMessagesAPI:
    """Replays scripted responses and records every request it receives."""

    def __init__(self):
        self.script: list = []
        self.requests: list[dict] = []
        self.reply = None
        api = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                api.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}})
                self._send(200, {"content-type": "application/json"},
                           json.dumps({"data": [], "has_more": False, "first_id": None, "last_id": None}).encode())

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                api.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                                     "body": body})
                status, headers, payload = api.script.pop(0) if api.script else api.reply(body)
                self._send(status, headers, payload)

            def _send(self, status, headers, payload):
                self.send_response(status)
                for key, value in {"content-length": str(len(payload)), **headers}.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"


def error(status: int, kind: str, headers: dict | None = None):
    payload = json.dumps({"type": "error", "error": {"type": kind, "message": f"{kind} from local server"}}).encode()
    return status, {"content-type": "application/json", **(headers or {})}, payload


def streamed(text: str, **options):
    return 200, {"content-type": "text/event-stream"}, message_stream(text, **options)


@skipIf(AnthropicAPI is None, "Нужно дополнение anthropic")
class AnthropicProviderTests(TestCase):
    def setUp(self):
        self.api = LocalMessagesAPI().__enter__()
        self.addCleanup(self.api.__exit__)
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        environment = patch.dict(os.environ, {
            "ANTHROPIC_BASE_URL": self.api.url, "ANTHROPIC_API_KEY": "local-test-key",
            "HOME": home.name, "XDG_CONFIG_HOME": home.name,
        })
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
            os.environ.pop(name, None)

    def test_request_uses_structured_output_effort_caching_and_refusal_fallback(self):
        self.api.script.append(streamed('{"result": "по-русски"}'))
        backend = AnthropicAPI(30)
        self.assertEqual(backend.complete(MODEL, "Инструкции", '{"blocks": []}', SCHEMA), {"result": "по-русски"})
        request = self.api.requests[-1]
        body = request["body"]
        self.assertEqual(request["path"].split("?")[0], "/v1/messages")
        self.assertEqual(request["headers"]["authorization"], "Bearer local-test-key")
        # The pipeline owns retries, so the SDK must not resend on its own.
        self.assertEqual(request["headers"]["x-stainless-retry-count"], "0")
        self.assertIn(FALLBACK_BETA, request["headers"]["anthropic-beta"])
        self.assertTrue(body["stream"])
        self.assertEqual((body["model"], body["max_tokens"], body["fallbacks"]), ("claude-opus-5-5", MAX_TOKENS, "default"))
        self.assertEqual(body["output_config"], {"format": {"type": "json_schema", "schema": SCHEMA}, "effort": "low"})
        self.assertEqual(body["system"], [{"type": "text", "text": "Инструкции", "cache_control": {"type": "ephemeral"}}])
        self.assertEqual(body["messages"], [{"role": "user", "content": '{"blocks": []}'}])
        self.assertNotIn("thinking", body)
        self.assertEqual((backend.usage.input, backend.usage.cached_input, backend.usage.output), (55, 20, 12))

    def test_empty_reasoning_leaves_effort_to_the_model(self):
        self.api.script.append(streamed('{"result": "x"}'))
        AnthropicAPI(30).complete(Model("claude-opus-5-5", ""), "I", "{}", SCHEMA)
        self.assertNotIn("effort", self.api.requests[-1]["body"]["output_config"])

    def test_only_rejections_before_the_stream_opens_are_retryable(self):
        cases = (
            (error(529, "overloaded_error", {"retry-after": "9"}), TransientProviderError, 9.0),
            (error(429, "rate_limit_error"), TransientProviderError, None),
            (error(500, "api_error"), TransientProviderError, None),
            # A gateway timeout may come after the model has worked on the request, so it is not resent.
            (error(504, "timeout_error"), ProviderError, None),
            (error(400, "invalid_request_error"), ProviderError, None),
            (error(404, "not_found_error"), ProviderError, None),
            (error(401, "authentication_error"), AuthenticationError, None),
            (error(403, "permission_error"), AuthenticationError, None),
            # An overload reported mid-stream may follow billed output, so it is final.
            ((200, {"content-type": "text/event-stream"}, message_stream("", cut_after_start=True)), ProviderError, None),
        )
        for response, expected, retry_after in cases:
            with self.subTest(status=response[0], body=response[2][:40]):
                self.api.script.append(response)
                with self.assertRaises(ProviderError) as failure:
                    AnthropicAPI(30).complete(MODEL, "I", "{}", SCHEMA)
                self.assertIs(type(failure.exception), expected)
                self.assertNotIn("local-test-key", str(failure.exception))
                if expected is TransientProviderError:
                    self.assertEqual(failure.exception.retry_after, retry_after)

    def test_refusal_truncation_and_malformed_json_are_reported(self):
        for response, expected in (
            (streamed("", stop_reason="refusal"), ProviderRefusal),
            (streamed('{"result": "обрез', stop_reason="max_tokens"), AnswerTooLong),
            (streamed("не JSON"), InvalidStructuredOutput),
            # A readable answer that the API itself calls unfinished is not kept either.
            (streamed('{"result": "часть"}', stop_reason="schema_enforcement_failed"), InvalidStructuredOutput),
        ):
            with self.subTest(expected=expected.__name__):
                self.api.script.append(response)
                with self.assertRaises(ProviderError) as failure:
                    AnthropicAPI(30).complete(MODEL, "I", "{}", SCHEMA)
                self.assertIs(type(failure.exception), expected)

    def test_check_lists_models_and_reports_missing_credentials(self):
        AnthropicAPI(30).check()
        self.assertTrue(self.api.requests[-1]["path"].startswith("/v1/models"))
        del os.environ["ANTHROPIC_API_KEY"]
        with self.assertRaisesRegex(AuthenticationError, "ant auth login"):
            AnthropicAPI(30).check()

    def test_missing_extra_explains_how_to_install_it(self):
        with patch.dict("sys.modules", {"anthropic": None}), self.assertRaisesRegex(ProviderError, "--extra anthropic"):
            AnthropicAPI(30)

    def test_parallel_translation_and_retry_through_the_cli(self):
        def reply(body):
            blocks = json.loads(body["messages"][0]["content"])["blocks"]
            answer = {"translations": [{"id": block["id"], "text": "Шёл сильный дождь."} for block in blocks]}
            return streamed(json.dumps(answer, ensure_ascii=False))

        self.api.reply = reply
        self.api.script.append(error(529, "overloaded_error"))
        with TemporaryDirectory() as directory:
            source = Path(directory) / "book.txt"
            # Each chapter is longer than one 2,400-character batch, so it opens its own lane.
            source.write_text("".join(f"第{n}章\n" + ("那天晚上下着大雨。" * 30 + "\n") * 10 for n in "一二三"),
                              encoding="utf-8")
            groups = list(batches(read_book(source, None, with_chapters=True), 2400, split_chapters=True))
            stdout, stderr = io.StringIO(), io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr), patch("ai_translator.pipeline.cancellable_sleep") as sleep:
                status = cli(["translate", str(source), "--provider", "anthropic-api", "--no-auto-glossary",
                              "--parallel", "3", "--json-events"])
            self.assertEqual(status, 0, stderr.getvalue() + stdout.getvalue())
            events = [json.loads(line) for line in stdout.getvalue().splitlines()]
            self.assertEqual(sleep.call_count, 1)
            self.assertEqual([event["attempt"] for event in events if event["event"] == "retry"], [1])
            self.assertEqual(next(e for e in events if e["event"] == "parallel")["lanes"], 3)
            self.assertNotIn("第", (Path(directory) / "book.ru.txt").read_text(encoding="utf-8"))
        posts = [request for request in self.api.requests if request["path"].startswith("/v1/messages")]
        # One request per batch, plus the resent overloaded one.
        self.assertEqual(len(posts), len(groups) + 1)
