"""Claude API provider built on the official Anthropic SDK (optional extra ``anthropic``)."""

from __future__ import annotations

import os
import re
from urllib.parse import urlsplit
from threading import Event, Thread
from time import monotonic
from typing import Any

from .config import Model
from .provider import (
    CANCELLED, PROXY_AUTH_MESSAGE, AnswerTooLong, AuthenticationError, InvalidStructuredOutput, ProviderCancelled, ProviderError,
    ProviderRefusal, TransientProviderError, Usage, _decode, check_cancelled, proxy_auth_required,
    redact_proxy_credentials, retry_after_seconds,
)

# Streaming keeps long translations clear of HTTP timeouts, so the output cap can be generous.
MAX_TOKENS = 64000
# A declined request is re-run server-side on the fallback model Anthropic picks for the refusal category.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
_TRANSIENT_STATUSES = frozenset({500, 502, 503, 529})
BROKEN_OFF = "Соединение с Claude API оборвалось до конца ответа. Запустите перевод снова"
BAD_ADDRESS = ("Адрес Claude API в ANTHROPIC_BASE_URL или адрес прокси в HTTPS_PROXY записан неверно. "
               "Проверьте эти переменные окружения.")
SIGN_IN = "Войдите командой ant auth login или задайте ANTHROPIC_API_KEY для провайдера anthropic-api."
# Optional request features that some models reject with HTTP 400. Such a rejection happens before the
# request is processed, so the request is resent once without the feature, and the model is remembered.
_EFFORT = "effort"
# Wording of a 400 that lists the levels a model takes, as opposed to one saying it takes no effort at all.
_EFFORT_VALUES = re.compile(r"input should be|invalid value|must be (?:one of|either)|expected one of"
                            r"|(?:allowed|valid|permitted|supported) values")
_FALLBACKS = "fallbacks"
# A 400 naming the model's own output cap, e.g. "max_tokens: 64000 > 32000, which is the maximum allowed ...".
_OUTPUT_CAP = re.compile(r"max_tokens:\s*(\d+)\s*>\s*(\d+)")


def _sdk():
    try:
        import anthropic
    except ImportError as exc:
        raise ProviderError(
            "Для провайдера anthropic-api установите дополнение: uv sync --locked --extra anthropic "
            "(с --extra desktop, если нужно окно) или пакет ai-translator[anthropic]."
        ) from exc
    return anthropic


def _retry_after(headers: Any) -> float | None:
    try:
        return retry_after_seconds(headers.get("retry-after"))
    except AttributeError:
        return None


def _credentials() -> dict[str, str]:
    """A key from the environment, trimmed; a stray newline or space inside it would otherwise fail as a network error."""
    found = {}
    for variable, option in (("ANTHROPIC_API_KEY", "api_key"), ("ANTHROPIC_AUTH_TOKEN", "auth_token")):
        value = os.environ.get(variable)
        if value is None or not value.strip():
            continue
        value = value.strip()
        if not all("!" <= char <= "~" for char in value):
            raise AuthenticationError(f"{variable} содержит недопустимые символы.")
        found[option] = value
    return found


# Error types an open stream can report in an event, with HTTP 200 already sent.
_STREAM_ERRORS = {
    "overloaded_error": "сервер перегружен",
    "api_error": "внутренняя ошибка сервера",
    "rate_limit_error": "превышен лимит запросов",
    "timeout_error": "сервер не успел ответить",
}


def _stream_error(exc: Exception) -> str | None:
    body = getattr(exc, "body", None)
    error = body.get("error") if isinstance(body, dict) else None
    kind = error.get("type") if isinstance(error, dict) else None
    if not isinstance(kind, str):
        return None
    return _STREAM_ERRORS.get(kind, kind[:60])


def _detail(exc: Exception) -> str:
    """The error message the API itself wrote. A body that is not the API's JSON, such as a proxy's HTML page,
    gives no detail, so markup never reaches the user."""
    body = getattr(exc, "body", None)
    if hasattr(exc, "status_code"):
        error = body.get("error") if isinstance(body, dict) else None
        message = error.get("message") if isinstance(error, dict) else None
        return redact_proxy_credentials(message)[:300] if isinstance(message, str) else ""
    return redact_proxy_credentials(str(getattr(exc, "message", "") or exc))[:300]


def _usage(usage: Any) -> dict[str, int]:
    """Billed tokens of every attempt. With a server-side fallback, top-level usage covers only the last one."""
    attempts = [entry for entry in (getattr(usage, "iterations", None) or [])
                if getattr(entry, "type", None) in ("message", "fallback_message")]
    if not any(getattr(entry, "type", None) == "fallback_message" for entry in attempts):
        attempts = [usage]
    totals = {"input_tokens": 0, "cached_input_tokens": 0, "cache_write_input_tokens": 0, "output_tokens": 0}
    for entry in attempts:
        cached = getattr(entry, "cache_read_input_tokens", None) or 0
        written = getattr(entry, "cache_creation_input_tokens", None) or 0
        totals["input_tokens"] += (getattr(entry, "input_tokens", None) or 0) + cached + written
        totals["cache_write_input_tokens"] += written
        totals["cached_input_tokens"] += cached
        totals["output_tokens"] += getattr(entry, "output_tokens", None) or 0
    return totals


# How long to wait for the reading thread after the stream was closed before leaving it behind.
CLOSE_GRACE = 1.0
# Checking the sign-in should not hold up a run for the whole request timeout.
CHECK_TIMEOUT = 20


class _Watchdog:
    """Close the stream at the overall deadline or when the run is cancelled.

    The SDK timeout bounds each network read, not the whole request, so a slow stream could run indefinitely.
    """

    def __init__(self, timeout: float):
        self.end = monotonic() + timeout
        self.reason: str | None = None
        self.fired_at: float | None = None
        self._done = Event()
        self._thread: Thread | None = None

    def watch(self, stream: Any) -> None:
        if self._done.is_set() or self.reason is not None:
            # The caller has already given up on this request, so a stream that opens late is closed at once.
            try:
                stream.close()
            except Exception:  # noqa: BLE001 - the reading thread reports the failure
                pass
            return

        def run():
            while not self._done.wait(max(0.0, min(0.05, self.end - monotonic()))):
                if self.reason is not None or CANCELLED.is_set() or monotonic() >= self.end:
                    self.fire("cancelled" if CANCELLED.is_set() else "timeout")
                    try:
                        stream.close()
                    except Exception:  # noqa: BLE001 - the reading thread reports the failure
                        pass
                    return

        self._thread = Thread(target=run, daemon=True)
        self._thread.start()

    def fire(self, reason: str) -> None:
        if self.reason is None:
            self.reason = reason
            self.fired_at = monotonic()

    def stop(self) -> None:
        self._done.set()
        if self._thread is not None:
            self._thread.join()


class _Rejected(Exception):
    """HTTP 400 before the stream opened, which may name an optional feature the model does not accept."""

    def __init__(self, error: Exception):
        super().__init__(str(error))
        self.error = error


class AnthropicAPI:
    def __init__(self, timeout: int):
        self.timeout = timeout
        self.usage = Usage()
        self.sdk = _sdk()
        self.unsupported: dict[str, set[str]] = {}
        # Models whose output cap is below MAX_TOKENS, learned from their 400 answer.
        self.output_caps: dict[str, int] = {}
        # The pipeline owns retries so every attempt is counted against the request budget, and a timed-out
        # request that may already be billed is never resent automatically.
        try:
            # A redirect would replay the book text and the key to another host, so it is reported instead.
            self.client = self.sdk.Anthropic(
                timeout=float(timeout), max_retries=0,
                http_client=self.sdk.DefaultHttpxClient(follow_redirects=False), **_credentials())
        except (TypeError, self.sdk.AnthropicError) as exc:
            # Missing or broken credentials of an ant auth profile or workload identity fail here.
            raise self._failure(exc, opened=False) from exc
        except Exception as exc:
            # A malformed base URL or proxy address is refused while the client is built; the HTTP library's
            # own wording is English and may repeat the address with its password.
            if not isinstance(exc, ProviderError) and (
                    isinstance(exc, ValueError) or type(exc).__name__ == "InvalidURL"):
                raise ProviderError(BAD_ADDRESS) from exc
            raise

    def _failure(self, exc: Exception, *, opened: bool) -> ProviderError:
        sdk = self.sdk
        if isinstance(exc, TypeError) and "authentication" in str(exc).casefold():
            return AuthenticationError(SIGN_IN)
        credentials_error = getattr(sdk, "CredentialsError", None)
        if credentials_error is not None and isinstance(exc, credentials_error):
            return AuthenticationError(f"Не удалось загрузить учётные данные Claude API. {_detail(exc)} {SIGN_IN}")
        if isinstance(exc, (sdk.AuthenticationError, sdk.PermissionDeniedError)):
            return AuthenticationError(f"Claude API отклонил вход: HTTP {exc.status_code}. {SIGN_IN}")
        if isinstance(exc, sdk.NotFoundError):
            return ProviderError("Claude API не нашёл модель. Проверьте имя модели в профиле.")
        spend_limits = tuple(
            error for name in ("EnforcedSpendLimitReachedError", "ContractSpendLimitReachedError",
                               "LinkedOrganizationSpendLimitReachedError")
            if isinstance(error := getattr(sdk, name, None), type)
        )
        if spend_limits and isinstance(exc, spend_limits):
            # A spend limit is reported as HTTP 429 but does not lift after a pause, so it is not resent.
            status = getattr(exc, "status_code", 429)
            return ProviderError(f"Claude API: достигнут лимит расходов (HTTP {status}). Повысьте лимит "
                                 "в консоли Claude или дождитесь его сброса, затем запустите перевод снова.")
        if opened and getattr(exc, "status_code", None) == 200 and (kind := _stream_error(exc)) is not None:
            # The answer broke off after the stream opened, so the request may be billed and is not resent.
            return ProviderError(f"Claude API прервал ответ: {kind}. Запустите перевод снова позже.")
        if isinstance(exc, (sdk.RateLimitError, sdk.InternalServerError)):
            message = f"Claude API HTTP {exc.status_code}. {_detail(exc)}".rstrip()
            # Only a rejection before the stream opened means the request was not processed. A gateway timeout
            # (504) can come after the model has already worked on the request, so it is not resent.
            # 501, 505 and the like never lift, so only an overload or a temporary server failure is resent.
            if not opened and (isinstance(exc, sdk.RateLimitError) or exc.status_code in _TRANSIENT_STATUSES):
                return TransientProviderError(message, _retry_after(exc.response.headers))
            return ProviderError(message)
        if isinstance(exc, sdk.APIStatusError) and 300 <= exc.status_code < 400:
            target = urlsplit(exc.response.headers.get("location", "")).hostname or "другой адрес"
            return ProviderError(f"Claude API перенаправил запрос на {target}. Проверьте ANTHROPIC_BASE_URL.")
        if isinstance(exc, sdk.APIStatusError):
            return ProviderError(f"Claude API HTTP {exc.status_code}. {_detail(exc)}".rstrip())
        if isinstance(exc, sdk.APITimeoutError):
            return ProviderError(f"Claude API не ответил за {self.timeout} с.")
        if isinstance(exc, sdk.APIConnectionError):
            if proxy_auth_required(exc):
                return ProviderError(PROXY_AUTH_MESSAGE)
            return ProviderError("Claude API недоступен. Проверьте подключение к сети.")
        if isinstance(exc, sdk.AnthropicError):
            return ProviderError(f"Claude API вернул ошибку: {type(exc).__name__}. {_detail(exc)}".rstrip())
        return ProviderError(f"Claude API вернул ошибку: {type(exc).__name__}.")

    def check(self) -> None:
        # Listing models confirms the credential without sending book text or spending tokens. It runs in its
        # own thread so a stop request or a silent network ends the wait, as during a translation.
        check_cancelled()
        limit = float(min(self.timeout, CHECK_TIMEOUT))
        outcome: dict[str, BaseException] = {}
        finished = Event()

        def list_models() -> None:
            try:
                self.client.with_options(timeout=limit).models.list(limit=1)
            except BaseException as exc:  # noqa: BLE001 - handed to the calling thread
                outcome["error"] = exc
            finally:
                finished.set()

        Thread(target=list_models, daemon=True).start()
        end = monotonic() + limit + CLOSE_GRACE
        while not finished.wait(0.05):
            if CANCELLED.is_set():
                raise ProviderCancelled
            if monotonic() >= end:
                raise ProviderError(f"Claude API не ответил за {int(limit)} с.")
        exc = outcome.get("error")
        if exc is None:
            return
        if CANCELLED.is_set():
            raise ProviderCancelled from exc
        if isinstance(exc, self.sdk.APITimeoutError):
            raise ProviderError(f"Claude API не ответил за {int(limit)} с.") from exc
        if isinstance(exc, self.sdk.NotFoundError):
            # The check asks for the model list and names no model, so a 404 means the address is wrong.
            raise ProviderError("Claude API не нашёл адрес списка моделей. Проверьте ANTHROPIC_BASE_URL и прокси.") from exc
        if isinstance(exc, (TypeError, self.sdk.AnthropicError)):
            raise self._failure(exc, opened=False) from exc
        if isinstance(exc, Exception):
            # A page that is not the API, such as a proxy's sign-in page, can break the SDK's own parsing.
            raise ProviderError("Claude API вернул неожиданный ответ на проверку входа. "
                                "Проверьте ANTHROPIC_BASE_URL и прокси.") from exc
        raise exc

    def _rejected_feature(self, exc: Exception, sent: set[str], model: Model) -> str | None:
        """The optional feature a 400 response names, if the request sent it."""
        if not isinstance(exc, self.sdk.BadRequestError):
            return None
        detail = str(getattr(exc, "message", "") or exc).casefold()
        if _EFFORT in sent and "effort" in detail and _EFFORT_VALUES.search(detail):
            # The model takes an effort, only not this one. Dropping it would run every later stage at the
            # model's default and cache the answers under a level they were not made with.
            raise ProviderError(f"Claude API не принимает уровень reasoning «{model.reasoning}» для модели "
                                f"{model.name}. Выберите другой уровень или оставьте поле пустым. {_detail(exc)}"
                                .rstrip()) from exc
        for feature, words in ((_EFFORT, ("effort",)), (_FALLBACKS, ("fallback", FALLBACK_BETA))):
            if feature in sent and any(word in detail for word in words):
                return feature
        return None

    def complete(self, model: Model, instructions: str, data: str, schema: dict) -> dict:
        while True:
            unsupported = self.unsupported.setdefault(model.name, set())
            features = set()
            options: dict[str, Any] = {"format": {"type": "json_schema", "schema": schema}}
            if model.reasoning and _EFFORT not in unsupported:
                options["effort"] = model.reasoning
                features.add(_EFFORT)
            extra: dict[str, Any] = {}
            if _FALLBACKS not in unsupported:
                extra = {"betas": [FALLBACK_BETA], "fallbacks": "default"}
                features.add(_FALLBACKS)
            cap = self.output_caps.get(model.name, MAX_TOKENS)
            try:
                message = self._stream(model, instructions, data, options, extra, cap)
            except _Rejected as rejected:
                lower = self._output_cap(rejected.error)
                if lower is not None and 0 < lower < cap:
                    # Like a rejected feature, this 400 came before any processing; resend under the model's cap.
                    self.output_caps[model.name] = lower
                    continue
                feature = self._rejected_feature(rejected.error, features, model)
                if feature is None:
                    raise self._failure(rejected.error, opened=False) from rejected.error
                # The model does not accept this parameter. The 400 came before any processing, so it is unbilled.
                unsupported.add(feature)
                continue
            return self._result(message, model.name)

    def _output_cap(self, exc: Exception) -> int | None:
        """The output cap a 400 response names for the model, if it is the reason for the refusal."""
        if not isinstance(exc, self.sdk.BadRequestError):
            return None
        found = _OUTPUT_CAP.search(str(getattr(exc, "message", "") or exc))
        return int(found.group(2)) if found else None

    def _stream(self, model: Model, instructions: str, data: str, options: dict, extra: dict,
                max_tokens: int = MAX_TOKENS) -> Any:
        check_cancelled()
        watchdog = _Watchdog(self.timeout)
        outcome: dict[str, Any] = {"opened": False}
        finished = Event()

        def read() -> None:
            try:
                with self.client.beta.messages.stream(
                    model=model.name,
                    max_tokens=max_tokens,
                    # The stage instructions repeat for every batch, so they are the cacheable prefix.
                    system=[{"type": "text", "text": instructions, "cache_control": {"type": "ephemeral"}}],
                    messages=[{"role": "user", "content": data}],
                    output_config=options,
                    **extra,
                ) as stream:
                    outcome["opened"] = True
                    kind = stream.response.headers.get("content-type", "")
                    if kind.split(";")[0].strip().casefold() != "text/event-stream":
                        # A proxy's or captive portal's page arrives with 200; it is not an answer to store.
                        raise ProviderError(f"Claude API вернул не поток событий ({kind[:60] or 'без типа'}). "
                                            "Проверьте ANTHROPIC_BASE_URL и прокси.")
                    watchdog.watch(stream)
                    outcome["message"] = stream.get_final_message()
            except BaseException as exc:  # noqa: BLE001 - handed to the calling thread
                outcome["error"] = exc
            finally:
                finished.set()

        # The stream is read in its own thread. Closing it from the watchdog wakes a pending read on Linux,
        # but not on macOS, where the read would wait for the SDK's read timeout; the caller does not wait for that.
        reader = Thread(target=read, daemon=True)
        reader.start()
        try:
            while not finished.wait(0.05):
                if CANCELLED.is_set() or monotonic() >= watchdog.end:
                    watchdog.fire("cancelled" if CANCELLED.is_set() else "timeout")
                if watchdog.fired_at is not None and monotonic() - watchdog.fired_at > CLOSE_GRACE:
                    break
        finally:
            watchdog.stop()
        if not finished.is_set():
            if watchdog.reason == "cancelled":
                raise ProviderCancelled
            raise ProviderError(f"Claude API не ответил за {self.timeout} с.")
        opened = outcome["opened"]
        exc = outcome.get("error")
        if exc is not None:
            if watchdog.reason == "cancelled":
                raise ProviderCancelled from exc
            if watchdog.reason == "timeout":
                raise ProviderError(f"Claude API не ответил за {self.timeout} с.") from exc
            if not opened and isinstance(exc, self.sdk.BadRequestError):
                raise _Rejected(exc) from exc
            if isinstance(exc, (TypeError, self.sdk.AnthropicError)):
                raise self._failure(exc, opened=opened) from exc
            if isinstance(exc, ProviderError):
                raise exc
            if opened and isinstance(exc, Exception):
                # The HTTP client reports a connection dropped in the middle of the body with its own errors.
                raise ProviderError(f"{BROKEN_OFF} ({type(exc).__name__}).") from exc
            raise exc
        message = outcome["message"]
        # A message that completed is kept even if the watchdog fired just after, so the paid answer is cached.
        if getattr(message, "stop_reason", None) is None:
            if watchdog.reason == "cancelled":
                raise ProviderCancelled
            if watchdog.reason == "timeout":
                raise ProviderError(f"Claude API не ответил за {self.timeout} с.")
            # The stream ended without its closing events, so the text is only the start of an answer. It is
            # neither cached nor sent back for a correction, since the request may already be billed.
            if (usage := getattr(message, "usage", None)) is not None:
                self.usage.add(_usage(usage), model.name)
            raise ProviderError(f"{BROKEN_OFF}.")
        return message

    def _result(self, message: Any, model: str) -> dict:
        self.usage.add(_usage(message.usage), model)
        if message.stop_reason == "refusal":
            raise ProviderRefusal("Claude API отклонил запрос.")
        if message.stop_reason == "schema_enforcement_failed":
            # What came out may be empty, cut short or even valid JSON with a part missing, so none of it is used.
            raise InvalidStructuredOutput("Ответ Claude API не сложился по заданной схеме.")
        if message.stop_reason == "max_tokens":
            raise AnswerTooLong("Ответ Claude API обрезан по лимиту длины. Уменьшите batch_chars в профиле.")
        if message.stop_reason == "model_context_window_exceeded":
            # A correction would resend an even longer request, so the batch size is the thing to change.
            raise AnswerTooLong("Ответ Claude API обрезан: запрос не помещается в контекст модели. "
                                "Уменьшите batch_chars в профиле.")
        content = list(message.content)
        # After a mid-stream refusal the partial output stays before the fallback block; only the text the
        # fallback model wrote after the last boundary is the answer.
        boundaries = [index for index, block in enumerate(content) if block.type == "fallback"]
        if boundaries:
            content = content[boundaries[-1] + 1:]
        text = "".join(block.text for block in content if block.type == "text")
        if not text:
            raise InvalidStructuredOutput("Claude API не вернул текст ответа.")
        return _decode(text)
