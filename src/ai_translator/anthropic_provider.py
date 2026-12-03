"""Claude API provider built on the official Anthropic SDK (optional extra ``anthropic``)."""

from __future__ import annotations

from typing import Any

from .config import Model
from .provider import (
    AuthenticationError, InvalidStructuredOutput, ProviderError, ProviderRefusal, TransientProviderError, Usage,
    _decode,
)

# Streaming keeps long translations clear of HTTP timeouts, so the output cap can be generous.
MAX_TOKENS = 64000
# A declined request is re-run server-side on the fallback model Anthropic picks for the refusal category.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
SIGN_IN = "Войдите командой ant auth login или задайте ANTHROPIC_API_KEY для провайдера anthropic-api."


def _sdk():
    try:
        import anthropic
    except ImportError as exc:
        raise ProviderError(
            "Для провайдера anthropic-api установите дополнение: uv sync --extra anthropic "
            "или пакет ai-translator[anthropic]."
        ) from exc
    return anthropic


def _retry_after(headers: Any) -> float | None:
    try:
        value = float(headers.get("retry-after", ""))
    except (AttributeError, TypeError, ValueError):
        return None
    return value if 0 <= value < float("inf") else None


class AnthropicAPI:
    def __init__(self, timeout: int):
        self.timeout = timeout
        self.usage = Usage()
        self.sdk = _sdk()
        # The pipeline owns retries so every attempt is counted against the request budget, and a timed-out
        # request that may already be billed is never resent automatically.
        self.client = self.sdk.Anthropic(timeout=float(timeout), max_retries=0)

    def _failure(self, exc: Exception, *, opened: bool) -> ProviderError:
        sdk = self.sdk
        if isinstance(exc, TypeError) and "authentication" in str(exc).casefold():
            return AuthenticationError(SIGN_IN)
        if isinstance(exc, (sdk.AuthenticationError, sdk.PermissionDeniedError)):
            return AuthenticationError(f"Claude API отклонил вход: HTTP {exc.status_code}. {SIGN_IN}")
        if isinstance(exc, sdk.NotFoundError):
            return ProviderError("Claude API не нашёл модель. Проверьте имя модели в профиле.")
        if isinstance(exc, (sdk.RateLimitError, sdk.InternalServerError)):
            message = f"Claude API HTTP {exc.status_code}. {exc.message[:300]}".rstrip()
            # Only a rejection before the stream opened means the request was not processed.
            if not opened:
                return TransientProviderError(message, _retry_after(exc.response.headers))
            return ProviderError(message)
        if isinstance(exc, sdk.APIStatusError):
            return ProviderError(f"Claude API HTTP {exc.status_code}. {exc.message[:300]}".rstrip())
        if isinstance(exc, sdk.APITimeoutError):
            return ProviderError(f"Claude API не ответил за {self.timeout} с.")
        if isinstance(exc, sdk.APIConnectionError):
            return ProviderError("Claude API недоступен. Проверьте подключение к сети.")
        return ProviderError(f"Claude API вернул ошибку: {type(exc).__name__}.")

    def check(self) -> None:
        # Listing models confirms the credential without sending book text or spending tokens.
        try:
            self.client.models.list(limit=1)
        except (TypeError, self.sdk.APIError) as exc:
            raise self._failure(exc, opened=False) from exc

    def complete(self, model: Model, instructions: str, data: str, schema: dict) -> dict:
        options: dict[str, Any] = {"format": {"type": "json_schema", "schema": schema}}
        if model.reasoning:
            options["effort"] = model.reasoning
        opened = False
        try:
            with self.client.beta.messages.stream(
                model=model.name,
                max_tokens=MAX_TOKENS,
                # The stage instructions repeat for every batch, so they are the cacheable prefix.
                system=[{"type": "text", "text": instructions, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": data}],
                output_config=options,
                betas=[FALLBACK_BETA],
                fallbacks="default",
            ) as stream:
                opened = True
                message = stream.get_final_message()
        except (TypeError, self.sdk.APIError) as exc:
            raise self._failure(exc, opened=opened) from exc

        usage = message.usage
        cached = usage.cache_read_input_tokens or 0
        self.usage.add({
            "input_tokens": usage.input_tokens + cached + (usage.cache_creation_input_tokens or 0),
            "cached_input_tokens": cached,
            "output_tokens": usage.output_tokens,
        })
        if message.stop_reason == "refusal":
            raise ProviderRefusal("Claude API отклонил запрос.")
        if message.stop_reason == "max_tokens":
            raise ProviderError("Ответ Claude API обрезан по лимиту длины.")
        text = "".join(block.text for block in message.content if block.type == "text")
        if not text:
            raise InvalidStructuredOutput("Claude API не вернул текст ответа.")
        return _decode(text)
