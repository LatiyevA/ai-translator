import errno
import json
import os
import re
import select
import shutil
import signal
import socket
import ssl
import subprocess
import tomllib
from contextlib import closing
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPConnection, HTTPException, HTTPSConnection, IncompleteRead
from io import StringIO
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory, TemporaryFile
from threading import BoundedSemaphore, Event, Lock, Thread
from time import monotonic, time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import (
    HTTPHandler, HTTPRedirectHandler, HTTPSHandler, Request, build_opener, getproxies, proxy_bypass,
)
from urllib.request import _parse_proxy  # type: ignore[attr-defined]  # what ProxyHandler itself uses
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config import Model
from .errors import toml_error
from .prices import Tokens
from .posix_job import run_posix_supervised
from .windows_job import run_supervised


class ProviderError(ValueError):
    pass


class AuthenticationError(ProviderError):
    pass


class InvalidStructuredOutput(ProviderError):
    pass


class ProviderRefusal(ProviderError):
    pass


class UsageLimit(ProviderError):
    """The subscription's usage limit is spent; the run can go on once it resets.

    ``resets_at`` is the moment of the reset in seconds since the epoch, when the provider named it.
    """

    def __init__(self, message: str, resets_at: float | None = None):
        super().__init__(message)
        self.resets_at = resets_at


class AnswerTooLong(ProviderError):
    """The answer was cut at the model's length limit, so the same request would only be cut and billed again."""


class ProviderCancelled(KeyboardInterrupt):
    """The run is being cancelled, so the request was stopped and its provider process killed."""


# Set when a run is being cancelled. Worker threads never receive KeyboardInterrupt, so provider calls poll
# this event and stop at once instead of running to their timeout.
CANCELLED = Event()


def check_cancelled() -> None:
    if CANCELLED.is_set():
        raise ProviderCancelled


def cancellable_sleep(delay: float) -> None:
    if CANCELLED.wait(delay):
        raise ProviderCancelled


_CREDENTIALS_IN_URL = re.compile(r"(?<=://)[^/@\s]+@")


def redact_proxy_credentials(text: str) -> str:
    """Hide the user and password of proxy addresses such as http://user:secret@proxy:8080."""
    return _CREDENTIALS_IN_URL.sub("[скрыто]@", text)


_PROXY_AUTHENTICATION = re.compile(r"\b407\b")
PROXY_AUTH_MESSAGE = ("Прокси требует авторизации (HTTP 407). Укажите логин и пароль в адресе прокси, например "
                      "HTTPS_PROXY=http://логин:пароль@прокси:порт.")


def proxy_auth_required(exc: BaseException) -> bool:
    """Whether a connection failed because the proxy asked for credentials, anywhere in the cause chain."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        text = str(current)
        if _PROXY_AUTHENTICATION.search(text) and ("proxy" in text.casefold() or "tunnel" in text.casefold()
                                                    or "proxy" in type(current).__name__.casefold()):
            return True
        current = current.__cause__ or current.__context__
    return False


class TransientProviderError(ProviderError):
    """A failure that waiting may cure, where resending cannot bill the user twice.

    A paid API raises it only for a request it refused unprocessed. A subscription CLI raises it for a lost
    network or an overloaded service too, since its requests are not paid for one by one.
    """

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


# Statuses that mean the request was not processed. Timeouts and dropped connections stay final
# because the provider may already have billed the request.
# 504 is left out: a gateway timeout can arrive after the model has processed and billed the request.
_TRANSIENT_HTTP = frozenset({429, 500, 502, 503})


def retry_after_seconds(value: object) -> float | None:
    """The wait a Retry-After header asks for: a number of seconds or an HTTP date (RFC 9110, section 10.2.3)."""
    if not isinstance(value, str) or not (text := value.strip()):
        return None
    try:
        seconds = float(text)
    except ValueError:
        try:
            moment = parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError, OverflowError):
            return None
        if moment.tzinfo is None:
            # An HTTP date is always in GMT, and the obsolete forms are read the same way.
            moment = moment.replace(tzinfo=timezone.utc)
        seconds = max(0.0, (moment - datetime.now(timezone.utc)).total_seconds())
    return seconds if 0 <= seconds < float("inf") else None


def _retry_after(headers) -> float | None:
    try:
        return retry_after_seconds(headers.get("Retry-After"))
    except AttributeError:
        return None


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_DNS_SLOTS = BoundedSemaphore(2)


class _ResponseDeadline:
    def __init__(self, timeout: float):
        self.end = monotonic() + timeout
        self.socket = None
        self.timer: Thread | None = None
        self.cancelled = False
        self._done = Event()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._done.set()
        if self.timer is not None:
            self.timer.join()
        if self.socket is not None:
            self.socket.close()

    def expired(self) -> bool:
        return monotonic() >= self.end

    def remaining(self) -> float:
        if CANCELLED.is_set():
            self.cancelled = True
            raise TimeoutError
        delay = self.end - monotonic()
        if delay <= 0:
            raise TimeoutError
        return delay

    def _watch(self) -> None:
        # Stop the read at the deadline, or as soon as the run is cancelled.
        while not self._done.wait(max(0.0, min(0.05, self.end - monotonic()))):
            if CANCELLED.is_set() or self.expired():
                self.cancelled = CANCELLED.is_set()
                self._interrupt_read()
                return

    def _resolve(self, address):
        # System DNS cannot be cancelled portably. Bound the wait and the number of stranded lookups.
        slots = _DNS_SLOTS
        if not slots.acquire(timeout=self.remaining()):
            raise TimeoutError
        completed = Queue(maxsize=1)

        def resolve():
            try:
                completed.put(socket.getaddrinfo(*address, type=socket.SOCK_STREAM))
            except Exception as exc:
                completed.put(exc)
            finally:
                slots.release()

        try:
            Thread(target=resolve, daemon=True).start()
        except RuntimeError:
            slots.release()
            raise OSError("Не удалось запустить поиск адреса OpenAI API.") from None
        try:
            result = completed.get(timeout=self.remaining())
        except Empty:
            raise TimeoutError from None
        if isinstance(result, OSError):
            raise result
        if isinstance(result, Exception):
            raise OSError("Не удалось определить адрес OpenAI API.") from result
        return result

    def dial(self, address, _timeout, source_address):
        addresses = self._resolve(address)
        last_error = None
        for family, kind, protocol, _, remote in addresses:
            delay = self.remaining()
            peer = None
            try:
                peer = socket.socket(family, kind, protocol)
                peer.settimeout(delay)
                if source_address:
                    peer.bind(source_address)
                peer.connect(remote)
            except OSError as exc:
                if peer is not None:
                    peer.close()
                last_error = exc
                continue
            except BaseException:
                if peer is not None:
                    peer.close()
                raise
            try:
                delay = self.remaining()
                # A duplicate remains valid through proxy CONNECT, TLS wrapping and urllib header handling.
                self.socket = socket.socket(fileno=socket.dup(peer.fileno()))
                timer = Thread(target=self._watch, daemon=True)
                timer.start()
                self.timer = timer
                return peer
            except BaseException:
                peer.close()
                raise
        raise last_error or OSError("Нет доступных адресов для OpenAI API.")

    def connection_factory(self, connection_type):
        def make_connection(*args, **kwargs):
            connection = connection_type(*args, **kwargs)
            connection._create_connection = self.dial
            connect = connection.connect

            def tracked_connect():
                connect()
                self.remaining()

            connection.connect = tracked_connect
            return connection
        return make_connection

    def _interrupt_read(self):
        try:
            self.socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


class _DeadlineHandler(HTTPHandler, HTTPSHandler):
    def __init__(self, deadline: _ResponseDeadline):
        super().__init__()
        self.deadline = deadline

    def http_open(self, request):
        return self.do_open(self.deadline.connection_factory(HTTPConnection), request)

    def https_open(self, request):
        return self.do_open(self.deadline.connection_factory(HTTPSConnection), request, context=self._context)


BAD_PROXY = "Адрес прокси в переменной HTTPS_PROXY записан неверно. Исправьте его или уберите переменную."


def _check_proxy(url: str) -> None:
    """Refuse a malformed proxy address before any request is counted against the budget."""
    parts = urlsplit(url)
    proxy = getproxies().get(parts.scheme)
    if not proxy or proxy_bypass(parts.hostname or ""):
        return
    try:
        _parse_proxy(proxy)
    except ValueError as exc:
        raise ProviderError(BAD_PROXY) from exc


def _api_open(request: Request, timeout: int, *, deadline: _ResponseDeadline):
    return build_opener(_NoRedirects(), _DeadlineHandler(deadline)).open(request, timeout=timeout)


_MAX_API_RESPONSE = 16 * 1024 * 1024
_MAX_CLI_STDOUT = 16 * 1024 * 1024
_MAX_CLI_STDERR = 2 * 1024 * 1024
_MAX_CLI_AUTH = 256 * 1024
# Seconds to wait for the output pipes once the provider itself has exited.
_PIPE_GRACE = 2.0
_UNDECODABLE_UTF8 = re.compile(r"[\udc80-\udcff]")


def _read_cli_pipe(stream, name: str, limit: int, provider: str, completed: Queue, data: bytearray) -> None:
    """Read a pipe into ``data``. Past the limit stdout fails, while stderr keeps only its start: a talkative
    CLI must not cost an answer that is already paid for."""
    try:
        while chunk := stream.read(65536 if name == "stderr" else min(65536, limit + 1 - len(data))):
            if name == "stderr":
                data.extend(chunk[:max(0, limit - len(data))])
                continue
            data.extend(chunk)
            if len(data) > limit:
                raise ProviderError(f"{provider}: поток {name} превышает допустимый объём.")
    except (OSError, ValueError) as exc:
        completed.put((name, exc))
    else:
        completed.put((name, data))


def _cli_exited(process: subprocess.Popen, *, own_group: bool) -> bool:
    # Keep the group leader's PID reserved until the group has been signalled.
    if own_group and hasattr(os, "waitid"):
        return os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
    if own_group and hasattr(select, "kqueue"):
        # kqueue exists only on macOS and BSD; typeshed omits it on Linux.
        event = select.kevent(process.pid, filter=select.KQ_FILTER_PROC,  # type: ignore[attr-defined]
                              flags=select.KQ_EV_ADD, fflags=select.KQ_NOTE_EXIT)  # type: ignore[attr-defined]
        with closing(select.kqueue()) as queue:
            try:
                notices = queue.control([event], 1, 0)
            except ProcessLookupError:
                return True
        for notice in notices:
            if notice.flags & select.KQ_EV_ERROR and notice.data != errno.ESRCH:  # type: ignore[attr-defined]
                raise OSError(notice.data, os.strerror(notice.data))
        return bool(notices)
    return process.poll() is not None


def _stop_cli_group(group: int) -> None:
    try:
        os.killpg(group, signal.SIGKILL)
    # macOS refuses a group whose last process has ended and is not collected yet.
    except (ProcessLookupError, PermissionError):
        pass


def _run_cli(args, *, provider: str, env: dict[str, str], timeout: int, input: str = "",
             cwd=None, errors: str = "strict", stderr_errors: str | None = None,
             auth: bool = False):
    own_group = os.name == "posix"
    deadline = monotonic() + timeout

    def execute(command, options, *, status_fd: int | None = None):
        check_cancelled()
        if monotonic() >= deadline:
            raise subprocess.TimeoutExpired(args, timeout)
        status_watch = None
        if status_fd is not None:
            status_watch = select.poll()
            status_watch.register(status_fd, select.POLLIN)
        # A regular file supplies stdin while both output pipes drain independently on every platform.
        with TemporaryFile() as prompt:
            prompt.write(input.encode("utf-8"))
            prompt.seek(0)
            with subprocess.Popen(command, stdin=prompt, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  cwd=cwd, env=env, bufsize=0, **options) as process:
                completed: Queue[tuple[str, object]] = Queue()
                captured: dict[str, Any] = {}
                buffers = {"stdout": bytearray(), "stderr": bytearray()}
                exited_at = None
                group = process.pid if own_group else None
                exited = False
                provider_status = None
                try:
                    for stream, name, limit in ((process.stdout, "stdout", _MAX_CLI_STDOUT),
                                                (process.stderr, "stderr", _MAX_CLI_STDERR)):
                        Thread(target=_read_cli_pipe, daemon=True,
                               args=(stream, name, _MAX_CLI_AUTH if auth else limit, provider, completed,
                                     buffers[name])).start()
                    while True:
                        if not exited and status_watch is not None and status_fd is not None and status_watch.poll(0):
                            provider_status = int(os.read(status_fd, 32))
                            exited = True
                        if not exited and (own_group or len(captured) == 2):
                            exited = _cli_exited(process, own_group=own_group)
                        if exited and group is not None:
                            _stop_cli_group(group)
                            group = None
                        if exited and len(captured) == 2:
                            break
                        if exited and exited_at is None:
                            exited_at = monotonic()
                        if exited_at is not None and monotonic() - exited_at > _PIPE_GRACE:
                            # A child that left the group can hold a pipe open after the provider has finished.
                            # What the provider wrote before it exited is all there is to read.
                            for pending in ("stdout", "stderr"):
                                captured.setdefault(pending, bytes(buffers[pending]))
                            break
                        remaining = deadline - monotonic()
                        if remaining <= 0:
                            raise subprocess.TimeoutExpired(args, timeout)
                        # The finally clause below kills the provider group.
                        check_cancelled()
                        try:
                            name, result = completed.get(timeout=min(remaining, 0.05))
                        except Empty:
                            continue
                        if isinstance(result, ProviderError):
                            raise result
                        if isinstance(result, (OSError, ValueError)):
                            raise ProviderError(f"Не удалось прочитать {name} процесса {provider}.") from result
                        captured[name] = result
                except BaseException:
                    if not own_group and process.poll() is None:
                        process.kill()
                    raise
                finally:
                    if group is not None:
                        _stop_cli_group(group)
                launcher_status = process.wait()
                status = launcher_status if provider_status is None else provider_status
                try:
                    stdout = captured["stdout"].decode("utf-8", errors)
                except UnicodeDecodeError:
                    if status == 0:
                        raise
                    # A failed run is explained by its stderr; damaged output must not hide that reason.
                    stdout = captured["stdout"].decode("utf-8", "replace")
                return subprocess.CompletedProcess(args, status, stdout,
                                                   captured["stderr"].decode("utf-8", stderr_errors or errors))

    if os.name == "nt":
        return run_supervised(args, execute)
    if own_group:
        return run_posix_supervised(args, execute)
    return execute(args, {})


def _token_count(value: object) -> int:
    return value if type(value) is int and value >= 0 else 0


def _cli_environment(config_var: str = "") -> dict[str, str]:
    runtime_vars = {
        "PATH", "HOME", "USER", "LOGNAME", config_var, "TMPDIR", "LANG", "LC_ALL",
        "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "DBUS_SESSION_BUS_ADDRESS",
        "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "ALL_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR",
        # A company proxy with its own root certificate: Node-based CLIs read these, others read the bundle paths.
        "NODE_EXTRA_CA_CERTS", "NODE_USE_SYSTEM_CA", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
        "SYSTEMROOT", "WINDIR", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "TMP", "TEMP",
        # npm installs codex and claude as .cmd shims, which need cmd.exe and the executable extensions to start node.
        # Claude Code on Windows finds Git Bash through this when bash.exe is not on PATH.
        "CLAUDE_CODE_GIT_BASH_PATH",
        "PATHEXT", "COMSPEC", "SYSTEMDRIVE", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
    }
    return {key: value for key, value in os.environ.items() if key.upper() in runtime_vars}

class Usage:
    _lock = Lock()

    def __init__(self) -> None:
        self.input = self.output = self.cached_input = 0
        # The same by model, for the price of a run with an API key.
        self.by_model: dict[str, Tokens] = {}

    def add(self, data: object, model: str | None = None) -> None:
        if not isinstance(data, dict):
            return
        details = data.get("input_tokens_details")
        cached = details.get("cached_tokens") if isinstance(details, dict) else None
        written = details.get("cache_write_tokens") if isinstance(details, dict) else None
        used = Tokens(*(_token_count(value) for value in (
            data.get("input_tokens"), data.get("cached_input_tokens", cached), data.get("cache_write_input_tokens", written), data.get("output_tokens"), 1)))
        with self._lock:
            self.input += used.input
            self.output += used.output
            self.cached_input += used.cached_input
            if model is not None:
                self.by_model[model] = self.by_model.get(model, Tokens()) + used


def _decode(text: str) -> dict:
    try:
        result = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise InvalidStructuredOutput("Модель вернула некорректный JSON.") from exc
    if not isinstance(result, dict):
        raise InvalidStructuredOutput("Ответ модели должен быть объектом JSON.")
    return result


def _decode_envelope(text: str, provider: str) -> dict:
    try:
        return _decode(text)
    except InvalidStructuredOutput as exc:
        raise ProviderError(f"{provider} вернул некорректный служебный ответ.") from exc


_CODEX_SIGN_IN = "Требуется вход через ChatGPT. Выполните codex login."
_CLAUDE_SIGNED_OUT = re.compile(
    r"\b401\b|/login|failed to authenticate|authentication_error|oauth token|invalid api key|not logged in"
)
_CODEX_SIGNED_OUT = re.compile(r"\b401\b|unauthorized|sign in again|log in again|log out|refresh token")


# What the subscription CLIs say about a spent limit: "You've hit your usage limit", "5-hour limit reached".
_LIMIT_REACHED = re.compile(r"quota|rate limit|usage limit|too many requests|limit reached|hit your (?:[\w-]+ ){0,3}limit")
# How the subscription CLIs report trouble that passes by itself: a lost network and an overloaded service.
_CLI_NETWORK = re.compile(
    r"\b(?:econnreset|econnrefused|enotfound|etimedout|eai_again|enetunreach|enetdown|ehostunreach|epipe)\b"
    r"|fetch failed|socket hang up|connection (?:error|reset|refused|closed|aborted|lost)|network (?:error|is unreachable)"
    r"|(?:unable|failed) to connect to|stream disconnected|error sending request|dns error|no such host"
    r"|failed to lookup address|temporary failure in name resolution|connection was closed")
_CLI_OVERLOAD = re.compile(
    r"overloaded|at capacity|high demand|internal server error|service (?:is )?(?:temporarily )?unavailable|bad gateway"
    r"|(?:api error:?|status(?: code)?:?|http(?: error)?:?|\(code) (?:500|502|503|529)\b|model is experiencing")


def _passing_trouble(name: str, diagnostic: str) -> TransientProviderError | None:
    """The failure to retry after a pause, if the lower-cased words of a subscription CLI describe one."""
    if _CLI_OVERLOAD.search(diagnostic):
        return TransientProviderError(f"Сервис {name} временно перегружен или не отвечает.")
    if _CLI_NETWORK.search(diagnostic):
        return TransientProviderError(f"{name} потерял связь с сервисом. Проверьте подключение к сети.")
    return None


# When it resets: "limit reached|1766415600", "try again in 2 hours 13 minutes", "resets 3pm (Europe/Moscow)". Only a
# time is taken from the message, since the rest of it may quote the request.
_RESET_MOMENT = re.compile(r"limit reached\|(\d{10})\b", re.IGNORECASE)
_RESET_DELAY = re.compile(r"(?:try again|resets?)(?: in| after)?((?:[ ,]+(?:and )?\d{1,4} ?(?:days?|hours?|hrs?|minutes?|mins?|[dhm])\b)+)",
                          re.IGNORECASE)
_RESET_CLOCK = re.compile(r"(?:try again|resets?)(?: at| on)? +((?:[a-z]{3,9}\.? \d{1,2}(?:st|nd|rd|th)?,?(?: \d{4},?)?(?: at)? )?"
                          r"(?:\d{1,2}(?::\d{2})? ?[ap]m|\d{1,2}:\d{2})\b(?: \([\w/+-]{2,40}\))?)", re.IGNORECASE)
_DELAY_UNITS = {"d": ("дн", 86400), "h": ("ч", 3600), "m": ("мин", 60)}
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_CLOCK = re.compile(r"(?:([a-z]{3})[a-z]*\.? (\d{1,2})(?:st|nd|rd|th)?,?(?: (\d{4}),?)?(?: at)? )?"
                    r"(\d{1,2})(?::(\d{2}))? ?([ap]m)?(?: \(([\w/+-]+)\))?")


def _clock_moment(text: str, now: float) -> float | None:
    """The next moment a clock time such as "3pm (Europe/Moscow)" or "Dec 23, 2026 5:00 AM" stands for."""
    match = _CLOCK.fullmatch(text.casefold())
    if match is None:
        return None
    month, day, year, hour, minute, half, zone = match.groups()
    try:
        # The zone's name keeps its case in the original text; without a zone the CLI means the computer's own.
        place = ZoneInfo(text[match.start(7):match.end(7)]) if zone else None
    except (ZoneInfoNotFoundError, ValueError, OSError):
        place = None  # Windows has no zone data of its own.
    today = datetime.fromtimestamp(now, place)
    hours = int(hour) % 12 + (12 if half == "pm" else 0) if half else int(hour)
    try:
        moment = today.replace(hour=hours, minute=int(minute or 0), second=0, microsecond=0)
        if month:
            moment = moment.replace(year=int(year or today.year), month=_MONTHS.index(month) + 1, day=int(day))
            if not year and moment < today - timedelta(days=1):
                moment = moment.replace(year=today.year + 1)
        elif moment <= today:
            moment += timedelta(days=1)
        return moment.timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _usage_limit(name: str, detail: str) -> UsageLimit:
    """Says which limit is spent and, when the CLI tells it, when the limit resets."""
    detail = " ".join(detail.split())
    when, resets_at, now = "", None, time()
    if moment := _RESET_MOMENT.search(detail):
        try:
            reset = datetime.fromtimestamp(int(moment[1]))
            when = f" Он сбросится {reset:%d.%m} в {reset:%H:%M}."
            resets_at = float(moment[1])
        except (OSError, OverflowError, ValueError):
            pass
    elif delay := _RESET_DELAY.search(detail):
        parts = re.findall(r"(\d+) ?([dhm])", delay[1].casefold())
        when = f" Он сбросится через {' '.join(f'{int(amount)} {_DELAY_UNITS[unit][0]}' for amount, unit in parts)}."
        resets_at = now + sum(int(amount) * _DELAY_UNITS[unit][1] for amount, unit in parts)
    elif clock := _RESET_CLOCK.search(detail):
        when = f" Время сброса по данным сервиса: {clock[1]}."
        resets_at = _clock_moment(clock[1], now)
    return UsageLimit(f"Достигнут лимит {name}.{when}", resets_at)


def _codex_failure(detail: str, default: str = "Codex завершился без результата.") -> ProviderError:
    if _LIMIT_REACHED.search(detail.casefold()):
        return _usage_limit("Codex", detail)
    message = _codex_failure_text(detail, default)
    if message == _CODEX_SIGN_IN:
        return AuthenticationError(message)
    if message == default and (trouble := _passing_trouble("Codex", detail.casefold())):
        return trouble
    return ProviderError(message)


def _codex_failure_text(detail: str, default: str) -> str:
    detail = detail.casefold()
    # An expired ChatGPT sign-in shows up only when a request is sent: codex login status reads the local file.
    if _CODEX_SIGNED_OUT.search(detail):
        return _CODEX_SIGN_IN
    if any(phrase in detail for phrase in ("unexpected argument", "unknown option", "unrecognized option")):
        return "Версия Codex CLI не поддерживает параметры запуска переводчика."
    if "model" in detail and any(phrase in detail for phrase in ("not supported", "not available", "not found")):
        return "Выбранная модель недоступна в Codex."
    return default


class Codex:
    def __init__(self, timeout: int):
        self.timeout = timeout
        self.usage = Usage()
        executable = shutil.which("codex")
        if not executable:
            raise ProviderError("Установите Codex CLI и выполните codex login.")
        self.executable = os.path.abspath(executable)
        self.env = _cli_environment("CODEX_HOME")
        auth_config = Path(self.env.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
        credentials = "file"
        if auth_config.is_file():
            try:
                with auth_config.open("rb") as stream:
                    credentials = tomllib.load(stream).get("cli_auth_credentials_store", "file")
            except tomllib.TOMLDecodeError as exc:
                raise ProviderError(f"Не удалось прочитать настройки Codex {auth_config}: {toml_error(exc)}.") from None
            except UnicodeDecodeError:
                raise ProviderError(f"Настройки Codex {auth_config} должны быть в кодировке UTF-8.") from None
            except OSError as exc:
                raise ProviderError(f"Не удалось прочитать настройки Codex {auth_config}: {exc.strerror or exc}.") from None
        if credentials not in ("file", "keyring", "auto"):
            raise ProviderError("Для перевода нужен постоянный вход Codex через ChatGPT.")
        self.auth_override = f"cli_auth_credentials_store={json.dumps(credentials)}"

    def check(self) -> None:
        try:
            status = _run_cli(
                [self.executable, "-c", self.auth_override, "login", "status"], provider="Codex", env=self.env,
                errors="replace", timeout=min(self.timeout, 20), auth=True,
            )
        except subprocess.TimeoutExpired as exc:
            raise ProviderError("Codex не ответил при проверке авторизации.") from exc
        lines = [line.strip().removeprefix("error:").strip()
                 for line in f"{status.stdout}\n{status.stderr}".casefold().splitlines()]
        if not status.returncode and any(line.startswith("logged in using chatgpt") for line in lines):
            return
        # Codex CLI 0.17x reports an API-key login as "API key configured"; older releases say "Logged in using".
        if any(line.startswith(("not logged in", "not signed in", "login required")) for line in lines) or (
            not status.returncode and any(line.startswith(("logged in using ", "api key configured")) for line in lines)
        ):
            raise AuthenticationError(_CODEX_SIGN_IN)
        raise _codex_failure(" ".join(lines), "Не удалось подтвердить вход через Codex.")

    def complete(self, model: Model, instructions: str, data: str, schema: dict) -> dict:
        with TemporaryDirectory(prefix="ai-translator-") as temporary:
            directory = Path(temporary).resolve()
            schema_path = directory / "schema.json"
            instructions_path = directory / "instructions.txt"
            schema_path.write_text(json.dumps(schema), encoding="utf-8")
            instructions_path.write_text(instructions, encoding="utf-8")
            args = [
                self.executable, "--ask-for-approval", "never", "exec",
                "--cd", str(directory), "--skip-git-repo-check", "--ephemeral",
                "--ignore-user-config", "--ignore-rules", "--sandbox", "read-only",
                "--disable", "shell_tool", "--disable", "multi_agent", "--disable", "multi_agent_v2",
                "--disable", "apps", "--disable", "plugins", "--disable", "hooks",
                "--disable", "remote_plugin", "--disable", "image_generation", "--disable", "goals",
                "--disable", "skill_search", "--enable", "skip_host_skill_discovery",
                "-c", 'web_search="disabled"', "--json",
                "-c", f"model_instructions_file={json.dumps(str(instructions_path), ensure_ascii=False)}",
                "-c", "project_doc_max_bytes=0",
                "-c", self.auth_override,
                "--output-schema", str(schema_path),
                "--model", model.name,
            ]
            if model.reasoning:
                args += ["-c", f"model_reasoning_effort={json.dumps(model.reasoning)}"]
            args.append("-")
            try:
                result = _run_cli(
                    args, input=data, provider="Codex", env=self.env,
                    # Preserve invalid bytes so a damaged line cannot hide a valid failure event.
                    errors="surrogateescape", stderr_errors="replace", timeout=self.timeout,
                )
            except subprocess.TimeoutExpired as exc:
                raise ProviderError(f"Codex не ответил за {self.timeout} с.") from exc
            detail = ""
            turn_failure = ""
            failed = False
            turn_started = turn_completed = False
            last_message = None
            malformed_stream = False
            damaged_utf8 = False
            for line in StringIO(result.stdout):
                if not line.strip():
                    continue
                if _UNDECODABLE_UTF8.search(line):
                    # Lines after the finished turn carry nothing the answer depends on.
                    damaged_utf8 = damaged_utf8 or not turn_completed
                    continue
                try:
                    event = json.loads(line)
                except (ValueError, RecursionError):
                    malformed_stream = True
                    continue
                if not isinstance(event, dict):
                    malformed_stream = True
                    continue
                kind = event.get("type")
                if not isinstance(kind, str) or not kind:
                    malformed_stream = True
                    continue
                if kind == "error":
                    # A failure that ends the run before any turn is reported only as a top-level event. Earlier
                    # ones may be reconnect notices, so the last one names the failure.
                    if not turn_failure and isinstance(event.get("message"), str) and event["message"]:
                        detail = event["message"]
                elif kind == "turn.failed":
                    failed = True
                    error = event.get("error")
                    if isinstance(error, dict) and isinstance(error.get("message"), str) and error["message"]:
                        detail = turn_failure = error["message"]
                elif kind == "turn.started":
                    if turn_started:
                        malformed_stream = True
                    turn_started = True
                elif kind == "turn.completed":
                    if not turn_started or turn_completed:
                        malformed_stream = True
                        continue
                    turn_completed = True
                    self.usage.add(event.get("usage"))
                elif kind == "item.completed" and turn_started and not turn_completed:
                    item = event.get("item")
                    item_type = item.get("type") if isinstance(item, dict) else None
                    if not isinstance(item_type, str) or not item_type:
                        malformed_stream = True
                    elif item_type == "agent_message":
                        last_message = item.get("text") if isinstance(item, dict) else None
                        if not isinstance(last_message, str):
                            malformed_stream = True
            if failed or result.returncode:
                if not detail:
                    detail = next(
                        (line for line in StringIO(result.stderr) if line.casefold().startswith("error:")), ""
                    )
                raise _codex_failure(detail)
            if damaged_utf8:
                raise ProviderError("Ответ Codex содержит повреждённый UTF-8.")
            if malformed_stream or not turn_completed or not isinstance(last_message, str):
                raise ProviderError("Codex не вернул завершённый ответ в потоке JSONL.")
            return _decode(last_message)


class Antigravity:
    _AUTH_FAILURES = (
        "authentication required", "authentication failed", "authentication interrupted",
        "authentication timed out", "authentication expired", "login required", "not signed in", "not authenticated",
    )

    def __init__(self, timeout: int):
        self.timeout = timeout
        self.usage = Usage()
        executable = shutil.which("agy")
        if not executable:
            raise ProviderError("Установите Antigravity CLI и войдите в личный аккаунт Google через agy.")
        self.executable = os.path.abspath(executable)
        self.env = _cli_environment()

    def _run(self, directory: Path, flags: list[str], prompt: str, *, auth: bool = False) -> tuple[dict | None, bool]:
        args = [
            self.executable, "--input-format", "stream-json", "--output-format", "stream-json",
            "--log-file", str(directory / "agy.log"), "--disable-slash-commands",
            "--settings", json.dumps({
                "toolPermission": "strict", "agentMode": "", "allowNonWorkspaceAccess": False,
                "modelProvider": "", "useG1Credits": False,
            }),
            *flags,
        ]
        timeout = min(self.timeout, 10) if auth else self.timeout
        try:
            result = _run_cli(args, provider="Antigravity", env=self.env, cwd=directory, input=prompt,
                              timeout=timeout, auth=auth, stderr_errors="replace")
        except subprocess.TimeoutExpired as exc:
            if auth:
                raise ProviderError(f"Проверка входа через Antigravity не завершилась за {timeout} с.") from exc
            raise ProviderError(f"Antigravity не ответил за {timeout} с.") from exc
        except UnicodeDecodeError as exc:
            raise ProviderError("Ответ Antigravity содержит повреждённый UTF-8.") from exc

        diagnostic = result.stderr.casefold()
        if auth and any(phrase in diagnostic for phrase in self._AUTH_FAILURES):
            self._fail(diagnostic)
        authenticated = auth and any(line.strip() == "authentication successful" for line in diagnostic.splitlines())
        reply = None
        for line in StringIO(result.stdout):
            if not line.strip():
                continue
            try:
                event = _decode_envelope(line, "Antigravity")
            except ProviderError:
                if result.returncode:
                    self._fail(diagnostic)
                raise
            event_type = event.get("event")
            if not isinstance(event_type, str) or not event_type:
                raise ProviderError("В потоке Antigravity отсутствует тип события.")
            if auth and event_type == "init":
                init = event.get("init")
                conversation = event.get("conversation_id")
                authenticated |= (isinstance(init, dict) and isinstance(init.get("cwd"), str)
                                  and isinstance(conversation, str) and bool(conversation))
            if event_type == "result":
                if reply is not None or not isinstance(event.get("result"), dict):
                    raise ProviderError("Antigravity вернул некорректное завершающее событие.")
                reply = event["result"]
        if reply is not None:
            error = reply.get("error")
            reason = reply.get("finished_reason")
            if isinstance(error, str):
                diagnostic += " " + error.casefold()
            if result.returncode or reply.get("status") != "SUCCESS" or reason or error:
                self._fail(diagnostic, reason)
        if result.returncode:
            self._fail(diagnostic)
        return reply, authenticated

    # Google services report an expired sign-in as HTTP 401 UNAUTHENTICATED.
    _SIGNED_OUT = re.compile(r"\b401\b|unauthenticated|invalid authentication credentials|re-?authenticate")

    @classmethod
    def _fail(cls, diagnostic: str, reason: object = None) -> None:
        if any(phrase in diagnostic for phrase in cls._AUTH_FAILURES) or cls._SIGNED_OUT.search(diagnostic):
            raise AuthenticationError("Войдите в личный аккаунт Google через agy.")
        if reason == "print_timeout":
            raise ProviderError("Истекло время ожидания ответа Antigravity.")
        if reason == "interrupted":
            raise ProviderError("Antigravity прервал выполнение запроса.")
        if any(phrase in diagnostic for phrase in ("provided but not defined", "unknown flag", "unknown option")):
            raise ProviderError("Обновите Antigravity CLI до версии с поддержкой настроек запуска и JSONL.")
        if _LIMIT_REACHED.search(diagnostic) or "out of credits" in diagnostic or "resource_exhausted" in diagnostic:
            raise _usage_limit("Antigravity", diagnostic)
        if "model" in diagnostic and any(phrase in diagnostic for phrase in ("not found", "not available", "unknown")):
            raise ProviderError("Выбранная модель недоступна в Antigravity.")
        if trouble := _passing_trouble("Antigravity", diagnostic):
            raise trouble
        raise ProviderError("Antigravity завершился без результата.")

    def check(self) -> bool:
        # Empty stdin can end a session without reporting its login state.
        with TemporaryDirectory(prefix="ai-translator-agy-") as directory:
            _, authenticated = self._run(Path(directory).resolve(), [], "", auth=True)
        return authenticated

    def complete(self, model: Model, instructions: str, data: str, schema: dict) -> dict:
        with TemporaryDirectory(prefix="ai-translator-agy-") as temporary:
            directory = Path(temporary).resolve()
            agents = directory / ".agents" / "agents"
            agents.mkdir(parents=True)
            agent = "ai-translator-literary-translation"
            (agents / f"{agent}.md").write_text(
                "---\n"
                f"name: {agent}\n"
                "description: Literary translation and editing without tools\n"
                "mainAgent: true\n"
                "subagent: false\n"
                "tools: []\n"
                "skills: []\n"
                "plugins: []\n"
                "commandExecutionPolicy: off\n"
                "---\n" + instructions,
                encoding="utf-8",
            )
            flags = ["--agent", agent, "--model", model.name, "--json-schema", json.dumps(schema)]
            if model.reasoning:
                flags += ["--effort", model.reasoning]
            prompt = json.dumps({"event": "user", "message": {"content": data}}, ensure_ascii=False) + "\n"
            reply, _ = self._run(directory, flags, prompt)
        if reply is None:
            raise ProviderError("Antigravity не вернул завершённый ответ в потоке JSONL.")
        # The provider counts the tokens of an answer even when it is not used, so they are counted first.
        if isinstance(usage := reply.get("usage"), dict):
            self.usage.add({**usage, "cached_input_tokens": usage.get("cache_read_tokens")})
        if "num_turns" in reply and (type(reply["num_turns"]) is not int or reply["num_turns"] != 1):
            raise ProviderError("Antigravity вернул результат с неожиданным числом ходов.")
        structured = reply.get("structured_output")
        if not isinstance(structured, dict):
            raise InvalidStructuredOutput("Antigravity не вернул объект по схеме.")
        return structured


class ClaudeCode:
    def __init__(self, timeout: int):
        self.timeout = timeout
        self.usage = Usage()
        executable = shutil.which("claude")
        if not executable:
            raise ProviderError("Установите Claude Code и выполните claude auth login.")
        # The CLI runs in a temporary folder, where a relative path from PATH would no longer lead to it.
        executable = os.path.abspath(executable)
        self.command = [executable, "--safe-mode", "--setting-sources", ""]
        self.env = _cli_environment("CLAUDE_CONFIG_DIR")

    def _run(self, args: list[str], timeout: int, prompt: str = "",
             system_prompt: str | None = None) -> subprocess.CompletedProcess:
        with TemporaryDirectory(prefix="ai-translator-claude-") as directory:
            cwd = Path(directory).resolve()
            if system_prompt is not None:
                # On Windows the npm shim claude.cmd runs through cmd.exe, which ends the command line at the first
                # line break, so the many-line instructions and every flag after them would be lost.
                instructions = cwd / "system-prompt.md"
                instructions.write_text(system_prompt, encoding="utf-8")
                args = [*args, "--system-prompt-file", str(instructions)]
            try:
                return _run_cli(
                    [*self.command, *args], provider="Claude Code", cwd=cwd,
                    input=prompt, env=self.env, stderr_errors="replace",
                    timeout=timeout, auth=args == ["auth", "status"],
                )
            except subprocess.TimeoutExpired as exc:
                raise ProviderError(f"Claude Code не ответил за {timeout} с.") from exc
            except UnicodeDecodeError as exc:
                raise ProviderError("Ответ Claude Code содержит повреждённый UTF-8.") from exc

    def check(self) -> None:
        result = self._run(["auth", "status"], min(self.timeout, 20))
        if result.returncode and "unknown option" in result.stderr.lower():
            raise ProviderError("Обновите Claude Code: установленная версия не поддерживает параметры безопасного запуска.")
        if result.returncode in (0, 1):
            try:
                status = _decode_envelope(result.stdout, "Claude Code")
            except ProviderError:
                status = {}
            logged_in = status.get("loggedIn")
            method = status.get("authMethod")
            if logged_in is False:
                raise AuthenticationError("Войдите в Claude Code через аккаунт Claude командой claude auth login.")
            if result.returncode == 0 and logged_in is True and isinstance(method, str) and method:
                if method == "claude.ai":
                    return
                raise AuthenticationError("Войдите в Claude Code через аккаунт Claude командой claude auth login.")
        raise ProviderError("Не удалось подтвердить вход через Claude Code.")

    def complete(self, model: Model, instructions: str, data: str, schema: dict) -> dict:
        args = [
            "--print", "--output-format", "json", "--json-schema", json.dumps(schema),
            "--model", model.name, "--tools", "",
            "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
            "--disallowedTools", "mcp__*", "--no-session-persistence",
        ]
        if model.reasoning:
            args += ["--effort", model.reasoning]
        result = self._run(args, self.timeout, data, instructions)
        try:
            envelope = _decode_envelope(result.stdout, "Claude Code")
        except ProviderError:
            if not result.returncode:
                raise
            envelope = {}
        if envelope.get("type") != "result":
            if result.returncode:
                raise self._failure(result.stderr, {})
            raise ProviderError("Claude Code вернул служебное сообщение вместо результата.")
        supplied_usage = envelope.get("usage")
        usage = supplied_usage if isinstance(supplied_usage, dict) else {}
        cached = _token_count(usage.get("cache_read_input_tokens"))
        self.usage.add({
            "input_tokens": _token_count(usage.get("input_tokens")) + cached
            + _token_count(usage.get("cache_creation_input_tokens")),
            "cached_input_tokens": cached,
            "output_tokens": usage.get("output_tokens"),
        })
        if envelope.get("stop_reason") == "refusal":
            raise ProviderRefusal("Claude Code отклонил запрос.")
        subtype = envelope.get("subtype")
        if subtype == "error_max_structured_output_retries" and envelope.get("is_error") is True:
            raise InvalidStructuredOutput("Claude Code не смог сформировать структурированный ответ.")
        if result.returncode or envelope.get("is_error") is True:
            raise self._failure(result.stderr, envelope)
        if subtype != "success" or envelope.get("is_error") is not False:
            raise ProviderError("Claude Code не подтвердил успешное завершение запроса.")
        response = envelope.get("structured_output")
        if response is None:
            if isinstance(envelope.get("result"), str) and envelope["result"].strip():
                # The model answered in plain words instead of the requested form; a correction usually helps.
                raise InvalidStructuredOutput("Ответ дан обычным текстом. Верни объект по схеме.")
            raise ProviderError("Claude Code не вернул структурированный ответ.")
        if not isinstance(response, dict):
            raise InvalidStructuredOutput("Структурированный ответ Claude Code должен быть объектом JSON.")
        return response

    @staticmethod
    def _failure(stderr: str, envelope: dict) -> ProviderError:
        errors = envelope.get("errors")
        details = [stderr, envelope.get("result"), envelope.get("error"), errors]
        if isinstance(errors, list):
            details.extend(errors)
        message = " ".join(detail for detail in details if isinstance(detail, str))
        diagnostic = message.casefold()
        if "output token maximum" in diagnostic or "prompt is too long" in diagnostic:
            return AnswerTooLong("Ответ Claude Code обрезан по лимиту длины. Уменьшите batch_chars в профиле.")
        if _LIMIT_REACHED.search(diagnostic):
            return _usage_limit("Claude Code", message)
        if _CLAUDE_SIGNED_OUT.search(diagnostic):
            # claude auth status reads only the local login, so an expired token shows up at the first request.
            return AuthenticationError("Войдите в Claude Code через аккаунт Claude командой claude auth login.")
        if trouble := _passing_trouble("Claude Code", diagnostic):
            return trouble
        return ProviderError("Claude Code завершился с ошибкой. Проверьте вход, модель и лимиты подписки.")


def _openai_key() -> str:
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        raise AuthenticationError("Задайте OPENAI_API_KEY для провайдера openai-api.")
    if not all("!" <= char <= "~" for char in key):
        raise AuthenticationError("OPENAI_API_KEY содержит недопустимые символы.")
    return key


def _openai_http_message(status: int, code: object, detail: str) -> str:
    """A Russian account of an OpenAI API error that says what to do; the server's words follow as a detail."""
    if status == 401:
        lead = "OpenAI API отклонил ключ. Проверьте OPENAI_API_KEY."
    elif code == "unsupported_country_region_territory":
        lead = "OpenAI API не обслуживает запросы из этой страны или региона."
    elif status == 403:
        lead = "OpenAI API отказал в доступе. Проверьте права ключа и проекта."
    elif code == "insufficient_quota":
        lead = "Исчерпан баланс или лимит расходов OpenAI API. Пополните счёт или поднимите лимит в кабинете OpenAI."
    elif status == 429:
        lead = "OpenAI API ограничил частоту запросов. Подождите или уменьшите число одновременных потоков."
    elif status == 404 or code == "model_not_found":
        lead = "OpenAI API не нашёл модель или адрес. Проверьте имя модели в профиле."
    elif status >= 500:
        lead = "OpenAI API временно не справляется с запросами."
    else:
        lead = "OpenAI API отклонил запрос."
    detail = " ".join(detail.split())[:300]
    return f"{lead} (HTTP {status}{': ' + detail.rstrip('.') if detail else ''}.)"


def _read_openai_response(request: Request, key: str, timeout: int) -> dict:
    with _ResponseDeadline(timeout) as deadline:
        try:
            with _api_open(request, timeout=timeout, deadline=deadline) as response:
                expected_length = getattr(response, "length", None)
                raw = response.read(_MAX_API_RESPONSE + 1)
        except HTTPError as exc:
            try:
                with exc:
                    envelope = json.loads(exc.read(65536).decode("utf-8"))
                error_details = envelope.get("error") if isinstance(envelope, dict) else None
                detail = error_details.get("message") if isinstance(error_details, dict) else None
                code = error_details.get("code") if isinstance(error_details, dict) else None
            except (ValueError, OSError, HTTPException, RecursionError):
                detail = code = None
            detail = redact_proxy_credentials((detail if isinstance(detail, str) else "").replace(key, "[скрыто]"))
            message = _openai_http_message(exc.code, code, detail)
            # A region the service does not serve is not a matter of the key.
            if exc.code == 401 or exc.code == 403 and code != "unsupported_country_region_territory":
                raise AuthenticationError(message) from exc
            # An exhausted account quota will not recover by waiting.
            if exc.code in _TRANSIENT_HTTP and code != "insufficient_quota":
                raise TransientProviderError(message, _retry_after(exc.headers)) from exc
            raise ProviderError(message) from exc
        except (OSError, HTTPException) as exc:
            if deadline.cancelled:
                raise ProviderCancelled from exc
            if deadline.expired() or isinstance(exc, TimeoutError):
                raise ProviderError(f"OpenAI API не ответил за {timeout} с.") from exc
            if isinstance(exc, IncompleteRead):
                raise ProviderError("Соединение с OpenAI API прервано до конца ответа.") from exc
            reason = exc.reason if isinstance(exc, URLError) else exc
            if isinstance(reason, ssl.SSLError):
                # A company proxy with its own root certificate is the usual cause; its detail helps the user.
                detail = redact_proxy_credentials(str(reason).replace(key, "[скрыто]"))
                raise ProviderError(f"OpenAI API: не удалось установить защищённое соединение. {detail[:300]}. "
                                    "Если сеть идёт через прокси компании, укажите его сертификат в SSL_CERT_FILE."
                                    ) from exc
            if proxy_auth_required(exc):
                raise ProviderError(PROXY_AUTH_MESSAGE) from exc
            raise ProviderError("OpenAI API недоступен. Проверьте подключение к сети или прокси.") from exc
        except ValueError as exc:
            # urllib refuses a malformed proxy address with an English message that repeats its password.
            raise ProviderError(BAD_PROXY) from exc
        if deadline.cancelled:
            raise ProviderCancelled
        if deadline.expired():
            raise ProviderError(f"OpenAI API не ответил за {timeout} с.")
    if len(raw) > _MAX_API_RESPONSE:
        raise ProviderError("Ответ OpenAI API превышает допустимые 16 МиБ.")
    if type(expected_length) is int and len(raw) < expected_length:
        raise ProviderError("Соединение с OpenAI API прервано до конца ответа.")
    try:
        return _decode_envelope(raw.decode("utf-8"), "OpenAI API")
    except UnicodeDecodeError as exc:
        raise ProviderError("Ответ OpenAI API содержит повреждённый UTF-8.") from exc


_GPT = re.compile(r"gpt-([0-9]+)(?:\.([0-9]+))?(?=-|$)")


class OpenAIAPI:
    def __init__(self, timeout: int):
        self.timeout = timeout
        self.usage = Usage()

    def check(self) -> None:
        _openai_key()
        _check_proxy("https://api.openai.com/v1/responses")

    def complete(self, model: Model, instructions: str, data: str, schema: dict) -> dict:
        body = {
            "model": model.name,
            "store": False,
            "instructions": instructions,
            "input": data,
            "text": {"format": {
                "type": "json_schema", "name": "translator", "strict": True, "schema": schema,
            }},
        }
        if model.reasoning:
            body["reasoning"] = {"effort": model.reasoning}
        if (version := _GPT.match(model.name)) and (int(version[1]), int(version[2] or 0)) >= (5, 6):
            # By default these models write every prompt to their cache for a quarter more than plain input. A batch is sent
            # once, and the instructions are shorter than the 1024 tokens that can be cached, so nothing would be read back.
            body["prompt_cache_options"] = {"mode": "explicit"}
        key = _openai_key()
        request = Request(
            "https://api.openai.com/v1/responses", data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {key}",
                     "Content-Type": "application/json"},
        )
        result = _read_openai_response(request, key, self.timeout)
        self.usage.add(result.get("usage") or {}, model.name)
        status = result.get("status")
        if status == "incomplete":
            details = result.get("incomplete_details")
            reason = details.get("reason") if isinstance(details, dict) else None
            if reason == "max_output_tokens":
                raise AnswerTooLong("Ответ OpenAI API обрезан по лимиту длины. Уменьшите batch_chars в профиле.")
            if reason == "content_filter":
                raise ProviderRefusal("OpenAI API прервал ответ фильтром содержимого.")
            raise ProviderError("OpenAI API вернул неполный ответ.")
        if status != "completed":
            error = result.get("error")
            cause = error.get("message") if isinstance(error, dict) else None
            detail = (f": {redact_proxy_credentials(cause.replace(key, '[скрыто]'))[:500].rstrip().rstrip('.')}"
                      if isinstance(cause, str) and cause.strip() else "")
            raise ProviderError(f"OpenAI API не завершил ответ{detail}.")
        output = result.get("output")
        text_output = []
        malformed = False
        if isinstance(output, list):
            for item in output:
                if not isinstance(item, dict) or item.get("type") != "message" or item.get("status") != "completed":
                    continue
                content_list = item.get("content")
                if not isinstance(content_list, list):
                    malformed = True
                    continue
                for content in content_list:
                    if not isinstance(content, dict):
                        malformed = True
                        continue
                    if content.get("type") == "refusal":
                        raise ProviderRefusal("OpenAI API отклонил запрос.")
                    if content.get("type") == "output_text":
                        text = content.get("text")
                        if isinstance(text, str):
                            text_output.append(text)
                        else:
                            malformed = True
        if malformed:
            raise ProviderError("OpenAI API вернул повреждённый блок ответа.")
        if text_output:
            return _decode("".join(text_output))
        raise ProviderError("OpenAI API не вернул текст перевода.")
