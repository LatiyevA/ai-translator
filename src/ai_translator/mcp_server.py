"""MCP server: lets Claude and other MCP clients run the translator through its own command line.

Every tool runs ``ai-translator ... --json-events`` in a child process, the same way the desktop window does, so the
server adds no second implementation of the pipeline. Quick commands (``doctor``, ``inspect``) answer in the same call.
A translation, a sample or a glossary run can take hours, so it starts as a background job that the client polls and
can stop; the answers already received stay in the SQLite cache, and the next run continues from there.

Provider keys never travel through the protocol: the child process inherits the environment that the MCP client
gives the server. A run with a provider billed per request needs an explicit request limit.
"""

import argparse
import csv
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import __version__
from .config import DEFAULT_MODELS, MAX_PARALLEL, STYLES
from .prices import PAID_PROVIDERS

PROVIDERS = tuple(DEFAULT_MODELS)
# These providers bill every request to an API key, unlike the subscription CLIs.
ACTIONS = ("translate", "sample", "glossary")
REVIEW_MODES = ("off", "changes", "repair")

QUICK_TIMEOUT = 180
# A translation of three thousand chapters is compared for some minutes.
CHECK_TIMEOUT = 900
MESSAGE_LIMIT = 500
MESSAGE_PAGE = 50
ROW_PAGE = 50
TEXT_LIMIT = 20_000
STOP_GRACE = 10.0
FINISHED_JOB_LIMIT = 50
PASSAGE_DAYS = 30
_FOLDERS = ("оригинал", "перевод", "готовый перевод")
_BY_JOINING = (".docx", ".docm", ".dotx", ".dotm", ".doc", ".wps", ".rtf", ".odt", ".ott", ".md", ".markdown", ".pdf", ".mobi", ".azw3", ".azw", ".prc")

MCP_MISSING = ("Для MCP-сервера нужно дополнение mcp. Установите его командой uv sync --extra mcp "
               "или uv tool install \"ai-translator[mcp]\".")

_FAILURE_EVENTS = ("error", "usage_error", "authentication", "budget", "cancelled")
# Events whose latest copy is enough to tell the client where a job stands.
_LATEST_EVENTS = ("progress", "usage", "projection", "request_budget", "request_budget_update", "requests", "parallel", "settings",
                  "plan", "inspection", "comparison", "cache_replay", "new_requests", "expected_cost", "kept_drafts", "fix", "fixes", "renames", "left_untranslated", "mending", "proofreading", "sample_range",
                  "limit_wait", "chapters_taken", "worn_phrases", "worst_chapters", "footnotes")


_GLOSSARY_LOCKS: dict[str, threading.Lock] = {}


def _passage_folder(text: str) -> Path:
    """The folder of one passage, named by its text, beside the cache key: the same passage finds its answers again."""
    import hashlib

    from .seal import key_path

    try:
        return key_path().parent / "passages" / hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]
    except ValueError as exc:
        raise ServerError(f"Не удалось создать папку для отрывка: {exc}") from None


def _forget_old_passages(passages: Path) -> None:
    """Remove passages nobody came back to: they hold the user's text, and nothing else would ever delete them."""
    limit = time.time() - PASSAGE_DAYS * 24 * 60 * 60
    try:
        for folder in passages.iterdir():
            files = [folder, *folder.iterdir()]
            if max(file.stat().st_mtime for file in files) < limit:
                shutil.rmtree(folder, ignore_errors=True)
    except OSError:
        pass


def _check_text(text: str) -> None:
    if not isinstance(text, str) or not text.strip():
        raise ServerError("Передайте непустой текст.")
    if len(text) > TEXT_LIMIT:
        raise ServerError(f"Отрывок длиннее {TEXT_LIMIT} знаков. Сохраните его в TXT и переведите как книгу.")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise ServerError("В тексте есть повреждённые символы (половины суррогатных пар). Скопируйте отрывок заново.") from None


class ServerError(ValueError):
    """A request the server refuses, or a command that failed; its text goes to the client as the tool error."""


def cli_command(arguments: Iterable[str]) -> list[str]:
    # -P keeps the server's working folder off the import path, where a json.py or queue.py would shadow the
    # standard library, as in the desktop worker.
    return [sys.executable, "-P", "-m", "ai_translator.cli", *arguments]


def child_environment() -> dict[str, str]:
    return {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}


def _windows_flag(name: str) -> int:
    # Typeshed declares these flags for Windows only, and the type check runs on Linux.
    return getattr(subprocess, name, 0)


def _popen_options() -> dict[str, Any]:
    # The child must never read the server's stdin: over stdio that is the MCP connection itself.
    options: dict[str, Any] = {"stdin": subprocess.DEVNULL, "env": child_environment()}
    if os.name == "nt":
        options["creationflags"] = _windows_flag("CREATE_NEW_PROCESS_GROUP") | _windows_flag("CREATE_NO_WINDOW")
    else:
        # Its own process group, so a stop reaches the provider processes it started too.
        options["start_new_session"] = True
    return options


def parse_events(text: str) -> list[dict[str, Any]]:
    events = []
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and isinstance(event.get("event"), str):
            events.append(event)
    return events


# The command line names its flags in messages; an MCP client has parameters of its own.
_PARAMETERS = {
    "--chapters": "from_chapter и until_chapter", "--batches": "batches", "--spread": "spread=true", "--without-original": "without_original=true", "--until-chapter": "until_chapter", "--from-chapter": "from_chapter", "--ready": "ready", "--edit-ready": "edit_ready=true", "--chapter": "chapters", "--config": "config", "--edit": "edit=true",
    "--encoding": "encoding", "--force": "overwrite=true", "--for sample": "action=sample", "--glossary": "glossary",
    "--list-chapters": "list_chapters", "--max-calls": "max_calls", "--max-cost": "max_cost", "--max-total-calls": "max_total_calls",
    "--no-auto-glossary": "auto_glossary=false", "--output": "output", "--parallel": "parallel",
    "--proofreading": "proofreading=true", "--mend": "mend=true", "--mend-of": "mend_of", "--title": "title", "--beside": "beside", "--author": "author", "--cover": "cover", "--provider": "provider", "--repair-review": "review=repair",
    "--retry-kept-drafts": "retry_kept_drafts=true", "--review-edits": "review=changes",
    "--leave-failed": "leave_failed=true", "--character-notes": "character_notes=true",
    "--skip-site-lines": "skip_site_lines=true",
    "--fresh-context": "fresh_context=true", "--fix": "fix", "--unfix": "unfix", "--remark": "remark",
    "--fix-text": "fix_text", "--fix-file": "fix_file", "--rename": "rename",
    "ai-translator join": "join_chapters", "--save-pairs": "save_pairs", "--save-glossary": "save_glossary", "--series": "series", "--start-batch": "start_batch", "--state": "state", "--txt-map": "txt_map",
    "--wait-for-limit": "wait_for_limit=true", "--model": "model", "--reasoning": "reasoning", "--style": "style", "--fandom": "fandom",
}
# A flag inside a path or a longer flag is left as it is.
_FLAG = re.compile(r"(?<![\w/\\.-])(?:" + "|".join(sorted(map(re.escape, _PARAMETERS), key=len, reverse=True)) + r")(?![\w/\\-])")


def client_words(message: str) -> str:
    """A message of the command line with the names of the tools' parameters in place of its flags."""
    return _FLAG.sub(lambda match: _PARAMETERS[match.group()], message)


def failure_message(code: int | None, events: list[dict[str, Any]], stderr: str = "") -> str:
    for event in reversed(events):
        if event["event"] in _FAILURE_EVENTS and isinstance(event.get("message"), str):
            option = _PARAMETERS.get(str(event.get("option")))
            return client_words(event["message"]) + (f" Параметр: {option}." if option else "")
    lines = [line for line in stderr.splitlines() if line.strip()]
    if lines:
        return lines[-1].strip()
    return f"Команда ai-translator завершилась с кодом {code}."


def _fields(event: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in event.items() if key not in ("event", "message")}


def _absolute(value: str, what: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ServerError(f"Укажите путь: {what}.")
    path = Path(value.strip()).expanduser()
    if not path.is_absolute():
        # The server's working folder depends on the client that started it, so a relative path is ambiguous.
        raise ServerError(f"Укажите абсолютный путь ({what}): {value}")
    return path


def existing_file(value: str, what: str) -> Path:
    path = _absolute(value, what)
    if what == "книга" and path.is_dir():
        raise ServerError(f"{path} — папка. Если в ней главы TXT, соберите их в одну книгу: join_chapters.")
    # A translation or its original may be a folder where every chapter is a file.
    if not path.is_file() and not (what in _FOLDERS and path.is_dir()):
        raise ServerError(f"Файл не найден ({what}): {path}")
    if what == "книга" and path.suffix.lower() in _BY_JOINING:
        # The command makes a TXT of it by itself; an estimate promises to write nothing, so an agent asks for the TXT.
        from .formats import unsupported_format

        raise ServerError(client_words(unsupported_format(path)))
    return path


def _optional_file(arguments: list[str], flag: str, value: str | None, what: str) -> None:
    if value:
        arguments += [flag, str(existing_file(value, what))]


def _optional_path(arguments: list[str], flag: str, value: str | None, what: str) -> None:
    if value:
        arguments += [flag, str(_absolute(value, what))]


def _check_provider(provider: str | None) -> None:
    if provider is not None and provider not in PROVIDERS:
        raise ServerError(f"Неизвестный провайдер {provider!r}. Допустимы: {', '.join(PROVIDERS)}.")


def _check_parallel(parallel: int | None) -> None:
    if parallel is not None and not 1 <= parallel <= MAX_PARALLEL:
        raise ServerError(f"parallel должен быть от 1 до {MAX_PARALLEL}.")


def _chapter_arguments(chapters: list[int | str] | None) -> list[str]:
    arguments: list[str] = []
    for chapter in chapters or []:
        text = str(chapter).strip()
        if not text:
            raise ServerError("Пустой номер главы.")
        arguments += ["--chapter", text]
    return arguments


def _review_arguments(review: str, edit: bool) -> list[str]:
    if review not in REVIEW_MODES:
        raise ServerError(f"review принимает значения {', '.join(REVIEW_MODES)}.")
    if review != "off" and not edit:
        raise ServerError("Сверка (review) работает только вместе с редактурой: задайте edit=true.")
    return {"off": [], "changes": ["--review-edits"], "repair": ["--repair-review"]}[review]


def _request_arguments(action: str, leave_failed: bool, character_notes: bool, fresh_context: bool,
                       skip_site_lines: bool) -> list[str]:
    """Options that change which answers are asked for or accepted; an estimate needs the same as the run."""
    arguments = ["--character-notes"] if character_notes else []
    arguments += ["--skip-site-lines"] if skip_site_lines else []
    if action != "glossary":
        arguments += ["--leave-failed"] if leave_failed else []
        arguments += ["--fresh-context"] if fresh_context else []
    return arguments


def _retry_arguments(retry_kept_drafts: bool, edit: bool) -> list[str]:
    if retry_kept_drafts and not edit:
        raise ServerError("retry_kept_drafts работает только вместе с редактурой: задайте edit=true.")
    return ["--retry-kept-drafts"] if retry_kept_drafts else []


def _common(arguments: list[str], *, provider: str | None, config: str | None, glossary: str | None,
            state: str | None, encoding: str | None, txt_map: str | None, series: str | None = None,
            until_chapter: int | None = None, from_chapter: int | None = None, ready: str | None = None, edit_ready: bool = False,
            own: dict[str, str | None] | None = None) -> None:
    _check_provider(provider)
    if provider:
        arguments += ["--provider", provider]
    _optional_file(arguments, "--config", config, "файл параметров")
    # One word with its option, so that a wish which begins with a dash is no option of its own.
    arguments += [f"--{name}={value}" for name, value in (own or {}).items() if value is not None]
    _optional_file(arguments, "--glossary", glossary, "глоссарий")
    _optional_path(arguments, "--series", series, "имена серии")
    _optional_file(arguments, "--ready", ready, "готовый перевод")
    if edit_ready:
        arguments.append("--edit-ready")
    _optional_path(arguments, "--state", state, "кеш ответов")
    _optional_file(arguments, "--txt-map", txt_map, "карта границ TXT")
    if encoding:
        arguments += ["--encoding", encoding]
    for name, chapter in (("from_chapter", from_chapter), ("until_chapter", until_chapter)):
        if chapter is not None:
            if type(chapter) is not int or chapter < 1:
                raise ServerError(f"{name} должен быть целым числом от 1.")
            arguments += [f"--{name.replace('_', '-')}", str(chapter)]


def _utc(moment: float | None) -> str | None:
    return None if moment is None else time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))


@dataclass
class Job:
    id: str
    action: str
    book: str
    provider: str
    process: subprocess.Popen
    started: float = field(default_factory=time.time)
    temp_dir: Path | None = None
    text_output: Path | None = None
    # Files made for this one run, such as a list of fixes; they go when it ends, however it ends.
    scratch: Path | None = None
    state: str = "running"
    exit_code: int | None = None
    finished: float | None = None
    error: str | None = None
    text: str | None = None
    cancel_requested: bool = False
    next_index: int = 0
    messages: deque = field(default_factory=lambda: deque(maxlen=MESSAGE_LIMIT))
    latest: dict[str, dict[str, Any]] = field(default_factory=dict)
    outputs: list[dict[str, Any]] = field(default_factory=list)
    sample_pairs: list[dict[str, Any]] = field(default_factory=list)
    findings: list[dict[str, Any]] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    stderr: deque = field(default_factory=lambda: deque(maxlen=40))
    events: list[dict[str, Any]] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)
    done: threading.Event = field(default_factory=threading.Event)

    def record(self, event: dict[str, Any]) -> None:
        kind = event["event"]
        with self.lock:
            message = event.get("message")
            # A proofreading row comes back whole in its own list, so it does not push out the job's messages.
            if isinstance(message, str) and message and kind not in ("sample_pair", "proofreading_item"):
                # The other messages can quote the book or name a file, which stay as they are.
                shown = client_words(message) if kind in (*_FAILURE_EVENTS, "kept_drafts") else message
                self.messages.append({"index": self.next_index, "event": kind, "message": shown})
                self.next_index += 1
            if kind == "progress":
                self.latest.pop("limit_wait", None)
            if kind in _LATEST_EVENTS:
                self.latest[kind] = _fields(event)
            elif kind == "output":
                self.outputs.append(_fields(event))
            elif kind == "sample_pair":
                self.sample_pairs.append(_fields(event))
            elif kind == "proofreading_item":
                self.findings.append(_finding(event))
            elif kind in ("notice", "glossary_skipped", "fix_failed", "fixes_outdated", "series", "series_saved") and isinstance(message, str):
                self.notices.append(message)
            elif kind in ("names_respelled", "glossary_doubts", "gender_advice", "rename_advice") and isinstance(message, str):
                self.notices.append(client_words(message))
            if kind in _FAILURE_EVENTS:
                self.events.append(event)


def _finding(event: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in _fields(event).items() if key != "revision"}


def _fix_list(fixes: list[dict[str, str]]) -> Path:
    """A folder with the list of fixes in the form that the command line reads."""
    from .fixes import Wish, write_list

    wishes = []
    for number, entry in enumerate(fixes, 1):
        values = entry if isinstance(entry, dict) else {}
        if (values.keys() - {"phrase", "remark", "text"} or not all(isinstance(value, str) for value in values.values())
                or not values.get("phrase", "").strip() or values.get("remark") and "text" in values
                or "text" in values and not values["text"].strip()):
            raise ServerError(f"Исправление {number} в fixes: нужна строка phrase и одно из двух, remark или text.")
        wishes.append(Wish(values["phrase"], values.get("remark", ""), values.get("text")))
    folder = Path(tempfile.mkdtemp(prefix="ai-translator-fix-")).resolve()
    try:
        write_list(folder / "fixes.txt", wishes)
    except OSError as exc:
        shutil.rmtree(folder, ignore_errors=True)
        from .errors import os_error
        raise ServerError(f"Не удалось сохранить список исправлений: {os_error(exc)}") from None
    return folder


def _as_it_is(path: str) -> tuple[object, ...]:
    """What changes when the file, or a file of the folder, is written again."""
    place = Path(path)
    files = [place, *sorted(place.rglob("*"))] if place.is_dir() else [place]
    return tuple((str(file), state.st_mtime_ns, state.st_size) for file in files if (state := file.stat()) is not None)


class Translator:
    """The tools' logic, kept apart from the MCP package so that it can be tested and used without it."""

    def __init__(self, command: Callable[[Iterable[str]], list[str]] = cli_command):
        self.command = command
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()
        # The last check of a translation, by its arguments and the files as they were: the next pages of its list come from here.
        self._checked: tuple[object, list[dict[str, Any]]] | None = None

    # Quick commands -----------------------------------------------------------------------------------------

    def _quick(self, arguments: list[str], timeout: float = QUICK_TIMEOUT) -> tuple[int, list[dict[str, Any]], str]:
        options = _popen_options()
        try:
            completed = subprocess.run(self.command(arguments), capture_output=True, timeout=timeout, **options)
        except subprocess.TimeoutExpired:
            raise ServerError(f"Команда ai-translator не ответила за {int(timeout)} с.") from None
        except OSError as exc:
            raise ServerError(f"Не удалось запустить ai-translator: {exc}") from None
        stdout = completed.stdout.decode("utf-8", errors="replace")
        stderr = completed.stderr.decode("utf-8", errors="replace")
        return completed.returncode, parse_events(stdout), stderr

    def check_provider(self, provider: str) -> dict[str, Any]:
        _check_provider(provider)
        code, events, stderr = self._quick(["doctor", "--json-events", "--provider", provider])
        if code == 0:
            messages = [event["message"] for event in events if isinstance(event.get("message"), str)]
            return {"provider": provider, "signed_in": True, "message": " ".join(messages) or "Вход подтверждён."}
        if code == 4:
            return {"provider": provider, "signed_in": False, "message": failure_message(code, events, stderr)}
        raise ServerError(failure_message(code, events, stderr))

    def list_chapters(self, book: str, encoding: str | None = None, txt_map: str | None = None) -> dict[str, Any]:
        arguments = ["inspect", "--json-events", "--list-chapters", "--no-auto-glossary"]
        _common(arguments, provider=None, config=None, glossary=None, state=None, encoding=encoding, txt_map=txt_map)
        arguments += ["--", str(existing_file(book, "книга"))]
        code, events, stderr = self._quick(arguments)
        if code != 0:
            raise ServerError(failure_message(code, events, stderr))
        for event in events:
            if event["event"] == "chapters":
                chapters = event.get("chapters") or []
                return {"revision": event.get("revision"), "count": len(chapters), "chapters": chapters}
        raise ServerError("ai-translator не вернул список глав.")

    def estimate(self, book: str, action: str = "translate", provider: str | None = None, edit: bool = False,
                 review: str = "off", parallel: int | None = None, chapters: list[int | str] | None = None,
                 batches: int | None = None, start_batch: int | None = None, auto_glossary: bool = True,
                 glossary: str | None = None, config: str | None = None, state: str | None = None,
                 encoding: str | None = None, txt_map: str | None = None,
                 retry_kept_drafts: bool = False, leave_failed: bool = False, character_notes: bool = False,
                 fresh_context: bool = False, skip_site_lines: bool = False, spread: bool = False,
                 series: str | None = None, until_chapter: int | None = None,
                 from_chapter: int | None = None, ready: str | None = None, edit_ready: bool = False,
                 own: dict[str, str | None] | None = None) -> dict[str, Any]:
        if action not in ACTIONS:
            raise ServerError(f"action принимает значения {', '.join(ACTIONS)}.")
        _check_parallel(parallel)
        arguments = ["inspect", "--json-events", "--for", action]
        _common(arguments, provider=provider, config=config, glossary=glossary, state=state, encoding=encoding,
                txt_map=txt_map, series=series, until_chapter=until_chapter, from_chapter=from_chapter, ready=ready, edit_ready=edit_ready, own=own)
        if action != "glossary":
            if edit:
                arguments.append("--edit")
            arguments += _review_arguments(review, edit)
            arguments += _retry_arguments(retry_kept_drafts, edit)
        if not auto_glossary:
            arguments.append("--no-auto-glossary")
        if parallel is not None:
            arguments += ["--parallel", str(parallel)]
        arguments += _request_arguments(action, leave_failed, character_notes, fresh_context, skip_site_lines)
        arguments += _chapter_arguments(chapters)
        if batches is not None:
            arguments += ["--batches", str(batches)]
        if start_batch is not None:
            arguments += ["--start-batch", str(start_batch)]
        if spread:
            arguments.append("--spread")
        arguments += ["--", str(existing_file(book, "книга"))]
        return self._plan(action, arguments)

    def estimate_text(self, text: str, provider: str | None = None, edit: bool = False, review: str = "off",
                      glossary: str | None = None, config: str | None = None,
                      auto_glossary: bool = False, own: dict[str, str | None] | None = None) -> dict[str, Any]:
        """The plan for the same passage in translate_text, with the answers a stopped run has already saved."""
        _check_text(text)
        with tempfile.TemporaryDirectory(prefix="ai-translator-") as folder:
            source = Path(folder, "passage.txt")
            source.write_text(text, encoding="utf-8", newline="")
            arguments = ["inspect", "--json-events", "--for", "translate"]
            state = _passage_folder(text) / "cache.sqlite"
            _common(arguments, provider=provider, config=config, glossary=glossary,
                    state=str(state) if state.exists() else None, encoding="utf-8", txt_map=None, own=own)
            if edit:
                arguments.append("--edit")
            arguments += _review_arguments(review, edit)
            if not auto_glossary:
                arguments.append("--no-auto-glossary")
            return self._plan("text", [*arguments, "--", str(source)])

    def _plan(self, action: str, arguments: list[str]) -> dict[str, Any]:
        code, events, stderr = self._quick(arguments)
        if code != 0:
            raise ServerError(failure_message(code, events, stderr))
        result: dict[str, Any] = {"action": action}
        for event in events:
            result[event["event"]] = _fields(event)
        result["messages"] = [event["message"] for event in events if isinstance(event.get("message"), str)]
        return result

    def save_partial(self, book: str, provider: str, output: str | None = None, edit: bool = False,
                     review: str = "off", parallel: int | None = None, auto_glossary: bool = True,
                     glossary: str | None = None, config: str | None = None, state: str | None = None,
                     encoding: str | None = None, txt_map: str | None = None, overwrite: bool = False,
                     leave_failed: bool = False, character_notes: bool = False,
                     fresh_context: bool = False, skip_site_lines: bool = False, bilingual: bool = False,
                     name_list: bool = False, series: str | None = None, save_pairs: str | None = None,
                     proofreading: bool = False, until_chapter: int | None = None, footnotes: bool = False,
                     from_chapter: int | None = None, ready: str | None = None, edit_ready: bool = False,
                 own: dict[str, str | None] | None = None) -> dict[str, Any]:
        """The finished part of a book, written from the cache; a running job on the book does not get in the way."""
        _check_parallel(parallel)
        arguments = ["translate", "--json-events", "--partial"]
        _common(arguments, provider=provider, config=config, glossary=glossary, state=state, encoding=encoding,
                txt_map=txt_map, series=series, until_chapter=until_chapter, from_chapter=from_chapter, ready=ready, edit_ready=edit_ready, own=own)
        if edit:
            arguments.append("--edit")
        arguments += _review_arguments(review, edit)
        if not auto_glossary:
            arguments.append("--no-auto-glossary")
        arguments += _request_arguments("translate", leave_failed, character_notes, fresh_context, skip_site_lines)
        if bilingual:
            arguments.append("--bilingual")
        if name_list:
            arguments.append("--name-list")
        if footnotes:
            arguments.append("--footnotes")
        if proofreading:
            arguments.append("--proofreading")
        if parallel is not None:
            arguments += ["--parallel", str(parallel)]
        _optional_path(arguments, "-o", output, "выходной файл")
        _optional_path(arguments, "--save-pairs", save_pairs, "таблица")
        if overwrite:
            arguments.append("--force")
        code, events, stderr = self._quick([*arguments, "--", str(existing_file(book, "книга"))])
        if code != 0:
            raise ServerError(failure_message(code, events, stderr))
        found = {event["event"]: event for event in events}
        if "output" not in found:
            raise ServerError(found["notice"]["message"] if "notice" in found else "Готовая часть книги не сохранена.")
        paths = {event.get("role"): event["path"] for event in events if event["event"] == "output"}
        table = {"pairs": paths.pop("pairs")} if "pairs" in paths else {}
        result = {"path": next(iter(paths.values())), **table, **_fields(found["partial"])}
        if "proofreading" in found:
            result["proofreading"] = _fields(found["proofreading"])
            rows = [_finding(event) for event in events if event["event"] == "proofreading_item" and event.get("attention")]
            if rows:
                result.update(proofreading_items_total=len(rows), proofreading_items=rows[:ROW_PAGE])
        return result

    def join_chapters(self, folder: str, output: str | None = None, encoding: str | None = None,
                      overwrite: bool = False) -> dict[str, Any]:
        """One TXT from a folder where every chapter is a file."""
        from .webpage import PAGE_SUFFIXES

        source = _absolute(folder, "папка")
        if not source.is_dir() and not (source.suffix.lower() in {".zip", *PAGE_SUFFIXES} and source.is_file()):
            raise ServerError(f"Папка с главами не найдена: {source}")
        arguments = ["join", "--json-events"]
        _optional_path(arguments, "-o", output, "выходной файл")
        if encoding:
            arguments += ["--encoding", encoding]
        if overwrite:
            arguments.append("--force")
        code, events, stderr = self._quick([*arguments, "--", str(source)])
        if code != 0:
            raise ServerError(failure_message(code, events, stderr))
        found = {event["event"]: event for event in events}
        result = {"book": found["output"]["path"], **_fields(found["joined"])}
        if "chapter_gaps" in found:
            result["warning"] = found["chapter_gaps"]["message"]
        return result

    def unite_books(self, books: list[str], output: str, title: str | None = None, author: str | None = None, overwrite: bool = False,
                    chapters_per_file: int | None = None, tidy: bool = False, rename: dict[str, str] | None = None, cover: str | None = None, without_original: bool = False) -> dict[str, Any]:
        """One book of several finished ones, in the given order."""
        arguments = ["unite", "--json-events"]
        _optional_path(arguments, "-o", output, "выходной файл")
        for option, text in (("--title", title), ("--author", author)):
            if text:
                arguments.append(f"{option}={text}")
        if chapters_per_file is not None:
            arguments.append(f"--chapters-per-file={chapters_per_file}")
        if tidy:
            arguments.append("--tidy")
        if without_original:
            arguments.append("--without-original")
        if cover:
            arguments += ["--cover", str(existing_file(cover, "обложка"))]
        arguments += [f"--rename={old}={new}" for old, new in (rename or {}).items()]
        if overwrite:
            arguments.append("--force")
        code, events, stderr = self._quick([*arguments, "--", *(str(existing_file(book, "перевод")) for book in books)])
        if code != 0:
            raise ServerError(failure_message(code, events, stderr))
        found = {event["event"]: event for event in events}
        saved = [event["path"] for event in events if event["event"] == "output"]
        return {"book": saved[0], **({"saved": saved} if len(saved) > 1 else {}), **_fields(found["united"]),
                **({"tidied": found["tidied"]["paragraphs"]} if "tidied" in found else {}),
                **({"two_spellings": {pair["old"]: pair["new"] for pair in found["rename_advice"]["pairs"]}} if "rename_advice" in found else {})}

    def check_translation(self, original: str | None, translation: str, encoding: str | None = None, since: int = 0, glossary: str | None = None,
                          save_glossary: str | None = None, save_pairs: str | None = None, save_places: str | None = None, overwrite: bool = False, seen: str | None = None) -> dict[str, Any]:
        """The doubtful places of anyone's ready translation, a page at a time."""
        if since < 0:
            raise ServerError("since не может быть отрицательным.")
        arguments = ["check", "--json-events"]
        if encoding:
            arguments += ["--encoding", encoding]
        _optional_file(arguments, "--glossary", glossary, "глоссарий")
        _optional_file(arguments, "--seen", seen, "прежний список мест")
        _optional_path(arguments, "--save-glossary", save_glossary, "глоссарий")
        _optional_path(arguments, "--save-pairs", save_pairs, "таблица")
        _optional_path(arguments, "-o", save_places, "список мест")
        if overwrite:
            arguments.append("--force")
        books = [*([str(existing_file(original, "оригинал"))] if original else []), str(existing_file(translation, "перевод"))]
        saves = any((save_glossary, save_pairs, save_places))
        asked = None if saves else (arguments, books, *map(_as_it_is, filter(None, (*books, glossary, seen))))
        if since and asked is not None and self._checked is not None and self._checked[0] == asked:
            events = self._checked[1]
        else:
            code, events, stderr = self._quick([*arguments, "--", *books], CHECK_TIMEOUT)
            if code != 0:
                raise ServerError(failure_message(code, events, stderr))
            self._checked = asked, events
        rows = [_fields(event) for event in events if event["event"] == "check_item"]
        summary = next(event for event in events if event["event"] == "checked")
        shown = rows[since:since + ROW_PAGE]
        result = {**_fields(summary), "summary": summary["message"], "items_total": len(rows), "items": shown}
        if since + len(shown) < len(rows):
            result["next_since"] = since + len(shown)
        result.update({event["role"]: event["path"] for event in events if event["event"] == "output"})
        for event in events:
            if event["event"] == "names_learned":
                result["names"] = event["names"]
            elif event["event"] == "check_unfinished":
                # What start_job takes as from_chapter to go on from here.
                result["from_chapter"] = event["chapter"]
            elif event["event"] == "check_mendable":
                result["mendable"] = event["paragraphs"]
            elif event["event"] == "tidy_advice":
                # What unite_books with tidy sets in order.
                result["untidy"] = event["paragraphs"]
        return result

    def save_fixes(self, book: str, output: str, state: str | None = None, encoding: str | None = None,
                   txt_map: str | None = None, skip_site_lines: bool = False) -> dict[str, Any]:
        """The fixed paragraphs of a book as a list for fix_file."""
        arguments = ["inspect", "--json-events"]
        _common(arguments, provider=None, config=None, glossary=None, state=state, encoding=encoding, txt_map=txt_map)
        if skip_site_lines:
            arguments.append("--skip-site-lines")
        _optional_path(arguments, "--save-fixes", output, "список исправлений")
        code, events, stderr = self._quick([*arguments, "--", str(existing_file(book, "книга"))])
        if code != 0:
            raise ServerError(failure_message(code, events, stderr))
        found = {event["event"]: event for event in events}
        if "output" not in found:
            raise ServerError(found["notice"]["message"] if "notice" in found else "Список исправлений не сохранён.")
        return {"path": found["output"]["path"], "paragraphs": found["fixes"]["paragraphs"]}

    # Background jobs ----------------------------------------------------------------------------------------

    def start_job(self, action: str, book: str, provider: str, output: str | None = None, edit: bool = False,
                  review: str = "off", parallel: int | None = None, chapters: list[int | str] | None = None,
                  batches: int | None = None, start_batch: int | None = None, auto_glossary: bool = True,
                  glossary: str | None = None, save_glossary: str | None = None, config: str | None = None,
                  state: str | None = None, encoding: str | None = None, txt_map: str | None = None,
                  max_calls: int | None = None, overwrite: bool = False, retry_kept_drafts: bool = False,
                  proofreading: bool = False, max_total_calls: int | None = None,
                  wait_for_limit: bool = False, leave_failed: bool = False, character_notes: bool = False,
                  fresh_context: bool = False, skip_site_lines: bool = False, fix: str | None = None, unfix: str | None = None,
                  remark: str | None = None, fix_text: str | None = None, fix_file: str | None = None, bilingual: bool = False,
                  fixes: list[dict[str, str]] | None = None, name_list: bool = False, mend: bool = False,
                  cover: str | None = None, spread: bool = False, rename: dict[str, str] | None = None,
                  series: str | None = None, save_pairs: str | None = None, until_chapter: int | None = None,
                  max_cost: float | None = None, footnotes: bool = False, mend_of: list[str] | None = None,
                  title: str | None = None, author: str | None = None, beside: list[str] | None = None,
                  from_chapter: int | None = None, ready: str | None = None, edit_ready: bool = False,
                 own: dict[str, str | None] | None = None) -> dict[str, Any]:
        if action not in ACTIONS:
            raise ServerError(f"action принимает значения {', '.join(ACTIONS)}.")
        if fixes and (fix, unfix, remark, fix_text, fix_file) != (None,) * 5:
            raise ServerError("Список fixes задаётся без fix, unfix, remark, fix_text и fix_file.")
        if action != "translate" and (fix, unfix, remark, fix_text, fix_file, fixes or None) != (None,) * 6:
            raise ServerError("Абзац исправляется в готовом переводе книги: задайте action=translate.")
        self._check_limit(provider, max_calls, max_cost)
        _check_parallel(parallel)
        if max_total_calls is not None and (type(max_total_calls) is not int or max_total_calls < -1):
            raise ServerError("max_total_calls должен быть целым числом не меньше 0, а -1 снимает общий лимит.")
        if proofreading and action == "glossary" or (mend or mend_of) and action != "translate":
            raise ServerError("Сводка вычитки (proofreading) есть у перевода и пробы, а mend исправляет только готовую книгу (action=translate).")
        if (until_chapter is not None or from_chapter is not None) and action == "sample":
            raise ServerError("from_chapter и until_chapter выбирают главы для перевода и глоссария; главы пробы задаёт chapters.")
        if ready is not None and action != "translate":
            raise ServerError("Готовый перевод (ready) входит в книгу: задайте action=translate.")
        source = existing_file(book, "книга")
        arguments = [action, "--json-events"]
        _common(arguments, provider=provider, config=config, glossary=glossary, state=state, encoding=encoding,
                txt_map=txt_map, series=series, until_chapter=until_chapter, from_chapter=from_chapter, ready=ready, edit_ready=edit_ready, own=own)
        if action != "glossary":
            if edit:
                arguments.append("--edit")
            arguments += _review_arguments(review, edit)
            arguments += _retry_arguments(retry_kept_drafts, edit)
            if not auto_glossary:
                arguments.append("--no-auto-glossary")
            if proofreading:
                arguments.append("--proofreading")
            if mend:
                arguments.append("--mend")
            if mend_of:
                arguments.append(f"--mend-of={','.join(mend_of)}")
        elif edit or review != "off":
            raise ServerError("Сбор глоссария не делает редактуру: уберите edit и review.")
        arguments += _request_arguments(action, leave_failed, character_notes, fresh_context, skip_site_lines)
        if parallel is not None:
            arguments += ["--parallel", str(parallel)]
        if action == "sample":
            arguments += _chapter_arguments(chapters)
            if batches is not None:
                arguments += ["--batches", str(batches)]
            if start_batch is not None:
                arguments += ["--start-batch", str(start_batch)]
            if spread:
                arguments.append("--spread")
            arguments += [f"--beside={_absolute(path, 'проба для сравнения')}" for path in beside or ()]
            arguments.append("--sample-pairs")
            if edit:
                arguments.append("--sample-versions")
        elif chapters or batches is not None or start_batch is not None or spread or beside:
            raise ServerError("Главы, пакеты и другая проба для сравнения задаются только для пробы (action=sample).")
        if bilingual:
            if action != "translate":
                raise ServerError("Двуязычной бывает книга, а не проба или глоссарий: задайте action=translate.")
            arguments.append("--bilingual")
        if name_list:
            if action != "translate":
                raise ServerError("Глава с именами добавляется в книгу: задайте action=translate.")
            arguments.append("--name-list")
        if footnotes:
            if action != "translate":
                raise ServerError("Сноски ставятся в книгу: задайте action=translate.")
            arguments.append("--footnotes")
        if cover is not None and action != "translate":
            raise ServerError("Обложка нужна книге: задайте action=translate.")
        _optional_path(arguments, "--cover", cover, "обложка")
        if (title or author) and action != "translate":
            raise ServerError("Название и автор нужны книге: задайте action=translate.")
        arguments += [f"{flag}={value}" for flag, value in (("--title", title), ("--author", author)) if value]
        if save_pairs is not None and action != "translate":
            raise ServerError("Таблица «оригинал и перевод» есть только у книги: задайте action=translate.")
        _optional_path(arguments, "--save-pairs", save_pairs, "таблица")
        if save_glossary:
            if action == "glossary":
                raise ServerError("Для сбора глоссария путь результата задаёт output.")
            arguments += ["--save-glossary", str(_absolute(save_glossary, "сохранение глоссария"))]
        # Joined to its flag, a phrase that starts with a dash is still a value.
        arguments += [f"{flag}={value}" for flag, value in (("--fix", fix), ("--unfix", unfix), ("--remark", remark),
                                                           ("--fix-text", fix_text))
                      if value is not None]
        _optional_path(arguments, "--fix-file", fix_file, "файл исправлений")
        if rename and action != "translate":
            raise ServerError("Имя заменяется в готовом переводе книги: задайте action=translate.")
        if rename and fixes:
            raise ServerError("Замена имён rename задаётся отдельно от fixes.")
        arguments += [f"--rename={old}={new}" for old, new in (rename or {}).items()]
        _optional_path(arguments, "-o", output, "выходной файл")
        if max_calls is not None:
            arguments += ["--max-calls", str(max_calls)]
        if max_cost is not None:
            arguments += ["--max-cost", str(max_cost)]
        if max_total_calls is not None:
            arguments += ["--max-total-calls", str(max_total_calls)]
        if wait_for_limit:
            arguments.append("--wait-for-limit")
        if overwrite:
            arguments.append("--force")
        arguments += ["--", str(source)]
        if not fixes:
            return self._launch(action, source, provider, arguments)
        scratch = _fix_list(fixes)
        arguments[-2:-2] = ["--fix-file", str(scratch / "fixes.txt")]
        try:
            return self._launch(action, source, provider, arguments, scratch=scratch)
        except ServerError:
            shutil.rmtree(scratch, ignore_errors=True)
            raise

    def translate_text(self, text: str, provider: str, edit: bool = False, review: str = "off",
                       glossary: str | None = None, config: str | None = None, auto_glossary: bool = False,
                       max_calls: int | None = None, wait_for_limit: bool = False, max_cost: float | None = None,
                       own: dict[str, str | None] | None = None) -> dict[str, Any]:
        _check_text(text)
        self._check_limit(provider, max_calls, max_cost, "estimate_text")
        folder = _passage_folder(text)
        source = folder / "passage.txt"
        try:
            _forget_old_passages(folder.parent)
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            source.write_text(text, encoding="utf-8", newline="")
        except OSError as exc:
            from .errors import os_error
            raise ServerError(f"Не удалось сохранить отрывок: {os_error(exc)}") from None
        target = folder / "passage.ru.txt"
        arguments = ["translate", "--json-events"]
        _common(arguments, provider=provider, config=config, glossary=glossary, state=str(folder / "cache.sqlite"),
                encoding="utf-8", txt_map=None, own=own)
        if edit:
            arguments.append("--edit")
        arguments += _review_arguments(review, edit)
        if not auto_glossary:
            arguments.append("--no-auto-glossary")
        if max_calls is not None:
            arguments += ["--max-calls", str(max_calls)]
        if max_cost is not None:
            arguments += ["--max-cost", str(max_cost)]
        if wait_for_limit:
            arguments.append("--wait-for-limit")
        arguments += ["--force", "-o", str(target), "--", str(source)]
        return self._launch("text", source, provider, arguments, temp_dir=folder, text_output=target)

    @staticmethod
    def _check_limit(provider: str, max_calls: int | None, max_cost: float | None = None, plan: str = "estimate") -> None:
        if not provider:
            raise ServerError(f"Укажите провайдера: {', '.join(PROVIDERS)}.")
        _check_provider(provider)
        if max_calls is not None and (type(max_calls) is not int or max_calls < 1):
            raise ServerError("max_calls должен быть целым числом не меньше 1.")
        if max_cost is not None and (type(max_cost) not in (int, float) or not max_cost > 0):
            raise ServerError("max_cost должен быть числом долларов больше нуля.")
        if provider in PAID_PROVIDERS and max_calls is None and max_cost is None:
            raise ServerError(f"Провайдер {provider} оплачивает каждый запрос по ключу API. Сначала вызовите {plan}, "
                              "покажите пользователю план запросов и передайте max_calls или max_cost, который он одобрил.")

    def _launch(self, action: str, source: Path, provider: str, arguments: list[str], *,
                temp_dir: Path | None = None, text_output: Path | None = None, scratch: Path | None = None) -> dict[str, Any]:
        with self.lock:
            for job in self.jobs.values():
                if job.state == "running" and job.book == str(source):
                    what = "этого отрывка" if temp_dir is not None else "этой книги"
                    raise ServerError(f"Для {what} уже идёт задание {job.id}. Дождитесь его или остановите "
                                      "через cancel_job.")
            self._forget_old_jobs()
            try:
                process = subprocess.Popen(self.command(arguments), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                           **_popen_options())
            except OSError as exc:
                raise ServerError(f"Не удалось запустить ai-translator: {exc}") from None
            job = Job(id=uuid.uuid4().hex[:12], action=action, book=str(source), provider=provider, process=process,
                      temp_dir=temp_dir, text_output=text_output, scratch=scratch)
            self.jobs[job.id] = job
        threading.Thread(target=self._read_stderr, args=(job,), daemon=True).start()
        threading.Thread(target=self._read_events, args=(job,), daemon=True).start()
        return self.job_status(job.id)

    def _forget_old_jobs(self) -> None:
        finished = [job for job in self.jobs.values() if job.state != "running"]
        for job in sorted(finished, key=lambda job: job.finished or 0)[:max(0, len(finished) - FINISHED_JOB_LIMIT)]:
            del self.jobs[job.id]

    @staticmethod
    def _read_stderr(job: Job) -> None:
        assert job.process.stderr is not None
        for raw in job.process.stderr:
            line = raw.decode("utf-8", errors="replace").rstrip()
            if line:
                with job.lock:
                    job.stderr.append(line)
        job.process.stderr.close()

    def _read_events(self, job: Job) -> None:
        assert job.process.stdout is not None
        try:
            for raw in job.process.stdout:
                for event in parse_events(raw.decode("utf-8", errors="replace")):
                    job.record(event)
        finally:
            job.process.stdout.close()
            code = job.process.wait()
            self._finish(job, code)

    @staticmethod
    def _finish(job: Job, code: int) -> None:
        text = None
        if code == 0 and job.text_output is not None:
            try:
                # Read as bytes, so the line ends stay as the passage had them.
                text = job.text_output.read_bytes().decode("utf-8")
            except OSError:
                text = None
        if job.scratch is not None:
            shutil.rmtree(job.scratch, ignore_errors=True)
        if job.temp_dir is not None and code == 0:
            # A stopped or failed passage keeps its cache, so a repeat call goes on with the answers already paid for.
            # The folder goes before the job reads as done: a repeat call after that makes the folder anew.
            shutil.rmtree(job.temp_dir, ignore_errors=True)
        with job.lock:
            job.exit_code = code
            job.finished = time.time()
            job.text = text
            if code == 0:
                job.state = "done"
            elif code == 130 or job.cancel_requested:
                job.state = "cancelled"
                job.error = failure_message(code, job.events, "\n".join(job.stderr)) if code == 130 else \
                    "Задание остановлено. Полученные ответы сохранены в кеше."
            else:
                job.state = "failed"
                job.error = failure_message(code, job.events, "\n".join(job.stderr))
        job.done.set()

    def _job(self, job_id: str) -> Job:
        job = self.jobs.get(job_id)
        if job is None:
            raise ServerError(f"Задание {job_id!r} не найдено. Список заданий даёт list_jobs; после перезапуска "
                              "сервера задания нужно запустить снова, кеш продолжит с места остановки.")
        return job

    def job_status(self, job_id: str, since: int = 0, rows_since: int = 0, rows_kind: str | None = None) -> dict[str, Any]:
        from .proofreading import Proofreading

        job = self._job(job_id)
        if rows_kind not in (None, "attention", *Proofreading.ATTENTION):
            raise ServerError(f"rows_kind принимает attention или одно из значений: {', '.join(Proofreading.ATTENTION)}.")
        with job.lock:
            end = job.finished or time.time()
            messages = [entry for entry in job.messages if entry["index"] >= since][:MESSAGE_PAGE]
            status: dict[str, Any] = {
                "job_id": job.id, "action": job.action, "book": job.book if job.action != "text" else None,
                "provider": job.provider, "state": job.state, "exit_code": job.exit_code,
                "started_at": _utc(job.started), "finished_at": _utc(job.finished),
                "elapsed_seconds": round(end - job.started), "cancel_requested": job.cancel_requested,
                "progress": job.latest.get("progress"), "usage": job.latest.get("usage"),
                "request_budget": job.latest.get("request_budget_update") or job.latest.get("request_budget"),
                "outputs": list(job.outputs) if job.action != "text" else [],
                "messages": messages,
                "next_since": messages[-1]["index"] + 1 if messages else max(since, job.next_index),
                "more_messages": bool(messages) and messages[-1]["index"] + 1 < job.next_index,
            }
            if job.error:
                status["error"] = job.error
            if job.notices:
                status["notices"] = job.notices[-10:]
            for kind in ("projection", "fix", "fixes", "renames", "kept_drafts", "left_untranslated", "mending", "proofreading", "plan", "limit_wait", "chapters_taken", "worn_phrases", "worst_chapters", "footnotes"):
                if kind in job.latest and (kind != "limit_wait" or job.state == "running"):
                    status[kind] = job.latest[kind]
            if job.action == "text" and job.state == "done":
                status["text"] = job.text
            findings = [row for row in job.findings if rows_kind is None or row.get("status") == rows_kind
                        or rows_kind == "attention" and row.get("attention")]
            for name, rows in (("sample_pairs", job.sample_pairs), ("proofreading_items", findings)):
                if rows:
                    first = max(0, rows_since)
                    status[f"{name}_total"] = len(rows)
                    status[name] = rows[first:first + ROW_PAGE]
                    status["next_rows_since"] = first + ROW_PAGE if first + ROW_PAGE < len(rows) else None
        return {key: value for key, value in status.items() if value is not None}

    def list_jobs(self) -> dict[str, Any]:
        with self.lock:
            jobs = list(self.jobs.values())
        summary = []
        for job in sorted(jobs, key=lambda job: job.started, reverse=True):
            with job.lock:
                summary.append({"job_id": job.id, "action": job.action, "state": job.state, "provider": job.provider,
                                "book": job.book if job.action != "text" else None, "started_at": _utc(job.started),
                                "progress": job.latest.get("progress")})
        return {"jobs": [{key: value for key, value in item.items() if value is not None} for item in summary]}

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        job = self._job(job_id)
        if job.state == "running":
            with job.lock:
                first = not job.cancel_requested
                job.cancel_requested = True
            if first:
                self._interrupt(job)
                threading.Thread(target=self._force_stop, args=(job,), daemon=True).start()
            job.done.wait(3)
        return self.job_status(job_id)

    @staticmethod
    def _interrupt(job: Job) -> None:
        process = job.process
        if os.name == "nt":
            from .windows_job import taskkill_command

            # As in the window: the tree stops at once; the cache keeps every answer written before.
            try:
                subprocess.run(taskkill_command(process.pid), capture_output=True, timeout=15,
                               creationflags=_windows_flag("CREATE_NO_WINDOW"))
            except (OSError, subprocess.TimeoutExpired):
                process.terminate()
            return
        try:
            # Ctrl+C for the whole group: the run reports its totals and stops cleanly.
            os.killpg(process.pid, signal.SIGINT)
        except (ProcessLookupError, PermissionError):
            pass

    @staticmethod
    def _force_stop(job: Job) -> None:
        if job.done.wait(STOP_GRACE) or os.name == "nt":
            if os.name == "nt" and job.process.poll() is None:
                job.process.kill()
            return
        try:
            os.killpg(job.process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    def shutdown(self, timeout: float = STOP_GRACE) -> None:
        """Stop the running jobs when the client closes the server, so no translation runs on unattended."""
        with self.lock:
            running = [job for job in self.jobs.values() if job.state == "running"]
        for job in running:
            with job.lock:
                job.cancel_requested = True
            self._interrupt(job)
        deadline = time.monotonic() + timeout
        for job in running:
            if not job.done.wait(max(0.0, deadline - time.monotonic())) and job.process.poll() is None:
                if os.name == "nt":
                    job.process.kill()
                else:
                    try:
                        os.killpg(job.process.pid, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        pass

    # Glossary files -----------------------------------------------------------------------------------------

    @staticmethod
    def read_pairs(path: str, find: str | None = None, since: int = 0, other: str | None = None) -> dict[str, Any]:
        """A page of the table that --save-pairs made: all of it, the paragraphs with the words or those that differ in ``other``."""
        from .fixes import _searched, equal_numbers, other_texts
        from .checking import other_translation
        from .pairs import TABLES, read_pairs

        def table(name: str) -> list[tuple[str, str, str]]:
            file = existing_file(name, "таблица")
            try:
                return read_pairs(file)
            except (ValueError, csv.Error):
                raise ServerError(f"{file} — не таблица «оригинал и перевод». Её создаёт save_pairs у start_job и save_partial.") from None
            except OSError as exc:
                from .errors import os_error
                raise ServerError(f"Не удалось прочитать таблицу: {os_error(exc)}") from None

        def rival(name: str) -> list[tuple[str, str, str]]:
            file = existing_file(name, "другой перевод")
            if file.suffix.lower() in TABLES:
                return table(name)
            try:
                return other_translation(file, [original for _, original, _ in pairs])
            except (ValueError, OSError) as exc:
                raise ServerError(client_words(str(exc))) from None

        pairs = table(path)
        rows = list(enumerate(pairs, 1))
        # Equal paragraphs are told apart by their number, as a fix names them.
        same = equal_numbers([_searched(original) for _, original, _ in pairs])
        differing = other_texts(pairs, rival(other)) if other is not None else {}
        if other is not None:
            rows = [row for row in rows if row[0] - 1 in differing]
        if find is not None:
            if not (wanted := _searched(find)):
                raise ServerError("find: укажите слова из перевода или оригинала.")
            rows = [row for row in rows if any(wanted in _searched(text) for text in row[1][1:])]
        first = max(0, since)
        page = [{"number": number, "chapter": chapter, "original": original, "translation": translation,
                 **({"phrase": f"{' '.join(original.split())} #{same[number - 1]}"} if same[number - 1] else {}),
                 **({"other": differing[number - 1]} if number - 1 in differing else {})}
                for number, (chapter, original, translation) in rows[first:first + ROW_PAGE]]
        return {"total": len(rows), "pairs": page, "next_since": first + ROW_PAGE if first + ROW_PAGE < len(rows) else None}

    @staticmethod
    def read_glossary(path: str) -> dict[str, Any]:
        from .pipeline import glossary_file, load_glossary

        file = existing_file(path, "глоссарий")
        try:
            entries = glossary_file(file)
            raw = json.loads(entries) if isinstance(entries, str) else entries
            load_glossary(file)
        except UnicodeDecodeError:
            raise ServerError(f"Глоссарий {file} должен быть в кодировке UTF-8.") from None
        except ValueError as exc:
            raise ServerError(str(exc)) from None
        except OSError as exc:
            from .errors import os_error
            raise ServerError(f"Не удалось прочитать глоссарий: {os_error(exc)}") from None
        return {"path": str(file), "count": len(raw), "entries": raw}

    @staticmethod
    def update_glossary(path: str, set_entries: dict[str, Any] | None = None,
                        remove: list[str] | None = None) -> dict[str, Any]:
        from .errors import os_error
        from .pipeline import parse_glossary
        from .publication import _locked, output_path

        file = _absolute(path, "глоссарий")
        if not set_entries and not remove:
            raise ServerError("Передайте записи в set или термины в remove.")
        if file.is_dir():
            raise ServerError(f"Нужен путь к файлу глоссария, а указана папка: {file}")
        if file.suffix.lower() in (".csv", ".tsv", ".txt", ".xlsx"):
            raise ServerError("Таблицу можно только прочитать. Возьмите её записи из read_glossary и сохраните их в новый файл .json.")
        # A glossary reached through a link is changed where it lives, and the link stays.
        target = file.resolve() if file.is_symlink() else file
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            # Calls of this server wait for each other; the translator's own lock file also keeps out a running job,
            # so no edit is lost.
            with _GLOSSARY_LOCKS.setdefault(str(output_path(target)), threading.Lock()), _locked([target]):
                return Translator._change_glossary(target, file, set_entries or {}, remove or [], parse_glossary)
        except OSError as exc:
            raise ServerError(f"Глоссарий не сохранён: {os_error(exc)}") from None
        except ValueError as exc:
            raise ServerError(str(exc)) from None

    @staticmethod
    def _change_glossary(target: Path, shown: Path, set_entries: dict[str, Any], remove: list[str],
                         parse_glossary: Callable[[str], Any]) -> dict[str, Any]:
        from .publication import replace_file

        def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, value in pairs:
                if key in result:
                    raise ServerError(f"В глоссарии {shown} повторяется ключ {key!r}. Исправьте файл вручную.")
                result[key] = value
            return result

        current: dict[str, Any] = {}
        mode = 0o644
        if target.exists():
            mode = stat.S_IMODE(target.stat().st_mode)
            try:
                current = json.loads(target.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
            except UnicodeDecodeError:
                raise ServerError(f"Глоссарий {shown} должен быть в кодировке UTF-8.") from None
            except ValueError as exc:
                raise ServerError(f"Не удалось прочитать глоссарий {shown}: {exc}") from None
            if not isinstance(current, dict):
                raise ServerError(f"Глоссарий {shown} должен быть объектом JSON.")
        missing = [term for term in remove if term not in current]
        if missing:
            raise ServerError(f"В глоссарии нет терминов: {', '.join(missing)}.")
        updated = {term: value for term, value in current.items() if term not in remove}
        updated.update(set_entries)
        content = json.dumps(updated, ensure_ascii=False, indent=2) + "\n"
        try:
            parse_glossary(content)
        except ValueError as exc:
            raise ServerError(f"Глоссарий не сохранён: {exc}") from None
        handle, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(content)
            # mkstemp makes the file private; the glossary keeps the permissions it had.
            os.chmod(temporary, mode)
            replace_file(Path(temporary), target)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        return {"path": str(shown), "count": len(updated), "set": sorted(set_entries), "removed": sorted(remove)}


INSTRUCTIONS = """\
Литературный перевод книг TXT, EPUB, FB2 и FB2.ZIP с китайского на русский через ai-translator.
Порядок работы: check_provider проверяет вход; list_chapters показывает главы; estimate считает запросы без \
обращения к модели; start_job с action=sample переводит пробу, а с action=translate всю книгу. Отрывок текста \
считает estimate_text и переводит translate_text. Долгие задания идут в фоне: следите за ними через job_status и \
останавливайте через cancel_job, ответы остаются в кеше.
Провайдеры openai-api и anthropic-api платные: перед запуском покажите пользователю план запросов и передайте \
одобренный им max_calls или max_cost. Пути к файлам указывайте абсолютные. Ключи API задаются в окружении сервера, не в вызовах."""


def build_server(translator: Translator | None = None):
    """The MCP server object. Imports the mcp package, which only the mcp extra installs."""
    from typing import Annotated, Literal

    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations
    from pydantic import Field

    tools = translator or Translator()
    server = MCPServer("ai-translator", version=__version__, instructions=INSTRUCTIONS)
    read_only = ToolAnnotations(read_only_hint=True, open_world_hint=False)

    def guarded(call: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        try:
            return call()
        except ServerError as exc:
            raise ToolError(str(exc)) from None

    Provider = Literal["codex", "openai-api", "claude-code", "antigravity", "anthropic-api"]
    Action = Literal["translate", "sample", "glossary"]
    Review = Literal["off", "changes", "repair"]
    Book = Annotated[str, Field(description="Абсолютный путь к книге TXT, EPUB, FB2 или FB2.ZIP.")]
    OptionalFile = Annotated[str | None, Field(description="Абсолютный путь, необязательно.")]
    Chapters = Annotated[list[int | str] | None, Field(
        description="Главы для пробы: номера или идентификаторы N@ревизия из list_chapters.")]

    RetryDrafts = Annotated[bool, Field(description=(
        "Снова запросить редактуру пакетов, для которых сохранён черновик (kept_drafts в статусе). Нужен edit=true."))]

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
    def check_provider(provider: Provider) -> dict[str, Any]:
        """Проверить вход у провайдера без перевода (ai-translator doctor)."""
        return guarded(lambda: tools.check_provider(provider))

    @server.tool(annotations=read_only)
    def list_chapters(book: Book, encoding: Annotated[str | None, Field(description="Кодировка TXT.")] = None,
                      txt_map: OptionalFile = None) -> dict[str, Any]:
        """Оглавление книги: номера, идентификаторы, названия и число блоков глав с китайским текстом."""
        return guarded(lambda: tools.list_chapters(book, encoding, txt_map))

    CharacterNotes = Annotated[bool, Field(description=(
        "При сборе терминов записывать пол, возраст и манеру речи героев, чтобы перевод их учитывал. Включайте с начала "
        "книги: для начатой термины будут запрошены заново."))]
    SkipSiteLines = Annotated[bool, Field(description=(
        "Убрать из книги строки, добавленные сайтом: «本章完», адреса, просьбы о голосах, а из TXT и повторённые главы. Включайте с начала книги."))]
    Spread = Annotated[bool, Field(description=(
        "Взять пакеты пробы из начала, середины и конца книги (batches задаёт число, по умолчанию 3). Без chapters и start_batch."))]
    Bilingual = Annotated[bool, Field(description=(
        "Поставить под каждым абзацем перевода китайский оригинал. Готовый перевод берётся из кеша без новых запросов."))]
    NameList = Annotated[bool, Field(description=(
        "Добавить в конец книги главу «Имена и термины»: русские имена, их иероглифы и пояснения из глоссария, а также меры, титулы и предметы вроде «шичэнь». Новых запросов нет."))]
    WithFootnotes = Annotated[bool, Field(description=(
        "Пояснить сноской меры, титулы и предметы, которые перевод называет по-китайски: «шичэнь», «ли», «сюцай». Новых запросов нет."))]
    SavePairs = Annotated[str | None, Field(description=(
        "Сохранить вместе с книгой таблицу XLSX, CSV или TMX «глава, оригинал, перевод» по этому абсолютному пути. Её читает read_pairs."))]
    FreshContext = Annotated[bool, Field(description=(
        "Запрашивать пакет заново и тогда, когда изменился только перевод перед ним. Обычно не нужно."))]
    LeaveFailed = Annotated[bool, Field(description=(
        "Оставлять на китайском абзац, который не удалось перевести, и продолжать, а не останавливаться. Число таких "
        "абзацев приходит в left_untranslated статуса. Включайте по решению пользователя."))]

    Series = Annotated[str | None, Field(description=(
        "Общие имена томов одной серии: абсолютный путь к .json. Каждый переведённый том дополняет файл, следующий берёт "
        "имена из него; для первого тома файла может не быть."))]
    UntilChapter = Annotated[int | None, Field(description=(
        "Взять только первые N глав (номер из list_chapters, предисловие тоже считается), не для пробы. Позже то же с большим N "
        "переведёт следующие главы, готовые возьмутся из кеша."))]
    FromChapter = Annotated[int | None, Field(description=(
        "Начать с главы N, а не с первой: для книги, начало которой уже прочитано. Вместе с until_chapter берутся главы с N по M."))]
    Ready = Annotated[str | None, Field(description=(
        "Чужой или прежний перевод этой книги, хотя бы и неполный, абсолютный путь, или таблица save_pairs: его абзацы войдут в книгу как есть, имена станут "
        "глоссарием, а модель переведёт только остальное. Для action=translate."))]
    EditReady = Annotated[bool, Field(description="Отредактировать и абзацы из ready. Нужен edit=true.")]
    OneModel = Annotated[str | None, Field(description=(
        "Модель для всех этапов вместо обычной, например claude-opus-5-6. Одному этапу её даёт запись edit=claude-opus-5-6; этапы: glossary, translate, edit, review."))]
    Reasoning = Annotated[str | None, Field(description="Уровень рассуждения для всех этапов или для одного: high, translate=medium.")]
    Style = Annotated[str | None, Field(description=(
        f"Пожелания к стилю своими словами или название готового: {', '.join(STYLES)}. Входит в каждый запрос: новый стиль в начатой книге переведёт её заново."))]
    Fandom = Annotated[str | None, Field(description="Фэндом, имена и термины которого модель должна знать.")]

    @server.tool(annotations=read_only)
    def estimate(book: Book, action: Action = "translate", provider: Provider | None = None, edit: bool = False,
                 review: Review = "off", parallel: int | None = None, chapters: Chapters = None,
                 batches: int | None = None, start_batch: int | None = None, auto_glossary: bool = True,
                 glossary: OptionalFile = None, config: OptionalFile = None, state: OptionalFile = None,
                 encoding: str | None = None, txt_map: OptionalFile = None,
                 retry_kept_drafts: RetryDrafts = False, leave_failed: LeaveFailed = False,
                 character_notes: CharacterNotes = False, fresh_context: FreshContext = False,
                 skip_site_lines: SkipSiteLines = False, spread: Spread = False, series: Series = None,
                 until_chapter: UntilChapter = None, from_chapter: FromChapter = None,
                 ready: Ready = None, edit_ready: EditReady = False,
                 model: OneModel = None, reasoning: Reasoning = None, style: Style = None, fandom: Fandom = None) -> dict[str, Any]:
        """Посчитать запросы к модели по этапам и ответы в кеше, не обращаясь к модели (ai-translator inspect).

        Показывает число запросов, а не деньги: сколько стоит вся книга, скажет проба, start_job с action=sample."""
        return guarded(lambda: tools.estimate(book, action, provider, edit, review, parallel, chapters, batches,
                                              start_batch, auto_glossary, glossary, config, state, encoding, txt_map,
                                              retry_kept_drafts, leave_failed, character_notes, fresh_context, skip_site_lines, spread, series, until_chapter, from_chapter, ready, edit_ready,
                                              own={"model": model, "reasoning": reasoning, "style": style, "fandom": fandom}))

    MaxCost = Annotated[float | None, Field(description=(
        "Остановить запуск, когда его запросы обойдутся в столько долларов. Только openai-api и anthropic-api."))]
    WaitForLimit = Annotated[bool, Field(description=(
        "Дождаться сброса лимита подписки и продолжить, а не останавливаться. Время ожидания видно в limit_wait статуса."))]
    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False))
    def save_partial(book: Book, provider: Provider, output: OptionalFile = None, edit: bool = False,
                     review: Review = "off", parallel: int | None = None, auto_glossary: bool = True,
                     glossary: OptionalFile = None, config: OptionalFile = None, state: OptionalFile = None,
                     encoding: str | None = None, txt_map: OptionalFile = None,
                     overwrite: Annotated[bool, Field(description="Разрешить замену существующего файла.")] = False,
                     leave_failed: LeaveFailed = False, character_notes: CharacterNotes = False,
                     fresh_context: FreshContext = False, skip_site_lines: SkipSiteLines = False,
                     bilingual: Bilingual = False, name_list: NameList = False, series: Series = None,
                     save_pairs: SavePairs = None,
                     proofreading: Annotated[bool, Field(description=(
                         "Проверить готовую часть: места, которые стоит посмотреть, приходят в proofreading_items, первые 50."))] = False,
                     until_chapter: UntilChapter = None, footnotes: WithFootnotes = False,
                     from_chapter: FromChapter = None, ready: Ready = None, edit_ready: EditReady = False,
                 model: OneModel = None, reasoning: Reasoning = None, style: Style = None, fandom: Fandom = None,
                     ) -> dict[str, Any]:
        """Сохранить уже переведённую часть книги из кеша, не обращаясь к модели; остальное останется на китайском.

        Работает и во время идущего перевода. Параметры задавайте те же, что у start_job."""
        return guarded(lambda: tools.save_partial(book, provider, output, edit, review, parallel, auto_glossary, glossary,
                                                  config, state, encoding, txt_map, overwrite, leave_failed, character_notes,
                                                  fresh_context, skip_site_lines, bilingual, name_list, series, save_pairs,
                                                  proofreading, until_chapter, footnotes, from_chapter, ready, edit_ready,
                                              own={"model": model, "reasoning": reasoning, "style": style, "fandom": fandom}))

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False))
    def join_chapters(folder: Annotated[str, Field(description="Абсолютный путь к папке или архиву ZIP, где каждая глава — свой файл TXT, страница HTML или документ Word, либо к одному документу DOCX, RTF, ODT, PDF или книге Kindle MOBI, AZW3.")],
                      output: OptionalFile = None, encoding: str | None = None,
                      overwrite: Annotated[bool, Field(description="Разрешить замену существующего файла.")] = False) -> dict[str, Any]:
        """Собрать папку с главами TXT, страницами HTML или документами Word в одну книгу TXT по порядку номеров; PDF с текстом и книга Kindle тоже становятся TXT. Без output книга ложится рядом с папкой."""
        return guarded(lambda: tools.join_chapters(folder, output, encoding, overwrite))

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False))
    def check_translation(translation: Annotated[str, Field(description="Абсолютный путь к русскому переводу TXT, EPUB, FB2, FB2.ZIP, DOCX, PDF или HTML либо к папке с главами.")],
                          original: Annotated[str | None, Field(description="Абсолютный путь к китайской книге в любом из этих форматов либо к папке с её главами. "
                                                                            "Без неё проверяются согласование слов, имена, род героев и главы, а двуязычная книга или таблица пар сверяется со своим же оригиналом.")] = None,
                          encoding: str | None = None,
                          since: Annotated[int, Field(description="С какого места продолжить: next_since из прошлого ответа.")] = 0,
                          glossary: OptionalFile = None,
                          save_glossary: Annotated[str | None, Field(description="Куда сохранить глоссарий с именами, найденными в переводе: .json, .xlsx или .csv.")] = None,
                          save_pairs: Annotated[str | None, Field(description="Куда сохранить таблицу «оригинал и перевод»: .xlsx, .csv или .tmx.")] = None,
                          save_places: Annotated[str | None, Field(description="Куда сохранить список сомнительных мест: .html для браузера, .txt, .xlsx или .csv.")] = None,
                          overwrite: Annotated[bool, Field(description="Разрешить замену существующих файлов.")] = False,
                          seen: Annotated[str | None, Field(description="Список из прошлой проверки (save_places в .txt, .xlsx или .csv): вернутся только новые места.")] = None) -> dict[str, Any]:
        """Сверить любой готовый перевод с оригиналом без обращения к модели, в том числе сделанный другой программой или человеком.

        Абзацы сопоставляются по главам и длине. В items места, где в переводе другое число, вещь, лицо или отрицание, и абзацы без перевода.
        С save_glossary имена из перевода становятся глоссарием, например для следующего тома. Если перевод оборвался, from_chapter
        называет главу, с которой его продолжит start_job, а с этим же переводом в ready готовые главы войдут в книгу. Из целого перевода start_job
        с ready и mend_of переведёт заново только сомнительные места, mendable говорит, сколько их. Без original поле untidy
        говорит, сколько абзацев приведёт в порядок unite_books с tidy."""
        return guarded(lambda: tools.check_translation(original, translation, encoding, since, glossary, save_glossary, save_pairs, save_places, overwrite, seen))

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False))
    def unite_books(books: Annotated[list[str], Field(description="Абсолютные пути к готовым книгам по порядку или к папке с главами.", min_length=1)],
                    output: Annotated[str, Field(description="Абсолютный путь к общей книге: .epub, .fb2, .docx, .html, .pdf или .txt.")],
                    title: str | None = None, author: str | None = None,
                    chapters_per_file: Annotated[int | None, Field(description="Разделить книгу на файлы по столько глав.", ge=1)] = None,
                    tidy: Annotated[bool, Field(description="Привести в порядок чужой перевод: тире, кавычки, пробелы, опечатки и абзацы, разорванные посреди фразы; строки сайта убрать.")] = False,
                    rename: Annotated[dict[str, str] | None, Field(description="Имена, которые заменить во всей книге во всех падежах: {\"Чен Вей\": \"Чэнь Вэй\"}.")] = None,
                    cover: Annotated[str | None, Field(description="Абсолютный путь к обложке JPEG или PNG вместо той, что в книгах.")] = None,
                    without_original: Annotated[bool, Field(description="Убрать из двуязычной книги абзацы на китайском.")] = False,
                    overwrite: Annotated[bool, Field(description="Разрешить замену существующего файла.")] = False) -> dict[str, Any]:
        """Соединить готовые книги в одну без обращения к модели: переведённые тома серии или части романа, переведённые по очереди.

        Одна книга сохраняется в другом формате. Если тома пишут одно имя по-разному, two_spellings называет замены для rename."""
        return guarded(lambda: tools.unite_books(books, output, title, author, overwrite, chapters_per_file, tidy, rename, cover, without_original))

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False))
    def save_fixes(book: Book, output: Annotated[str, Field(description="Абсолютный путь к новому файлу .txt.")],
                   state: OptionalFile = None, encoding: str | None = None, txt_map: OptionalFile = None,
                   skip_site_lines: SkipSiteLines = False) -> dict[str, Any]:
        """Сохранить исправленные абзацы книги списком, который принимает fix_file, без обращения к модели.

        Так исправления переносятся на другой компьютер или в перевод с другими параметрами."""
        return guarded(lambda: tools.save_fixes(book, output, state, encoding, txt_map, skip_site_lines))

    PassageText = Annotated[str, Field(description=f"Китайский текст, до {TEXT_LIMIT} знаков.")]

    @server.tool(annotations=read_only)
    def estimate_text(text: PassageText, provider: Provider | None = None, edit: bool = False, review: Review = "off",
                      glossary: OptionalFile = None, config: OptionalFile = None,
                      auto_glossary: bool = False, model: OneModel = None, reasoning: Reasoning = None, style: Style = None, fandom: Fandom = None) -> dict[str, Any]:
        """Посчитать запросы для отрывка, не обращаясь к модели. Параметры те же, что у translate_text."""
        return guarded(lambda: tools.estimate_text(text, provider, edit, review, glossary, config, auto_glossary,
                                                    own={"model": model, "reasoning": reasoning, "style": style, "fandom": fandom}))

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=True))
    def start_job(action: Action, book: Book, provider: Provider,
                  max_calls: Annotated[int | None, Field(
                      description="Максимум новых запросов за запуск. Для openai-api и anthropic-api обязателен он или max_cost.")] = None,
                  output: Annotated[str | None, Field(description="Абсолютный путь результата. По умолчанию рядом с "
                                                                  "книгой: книга.ru.epub, книга.sample.ru.txt. "
                                                                  "Перевод можно сохранить и в другом формате: .txt, .epub, .fb2, .fb2.zip, .docx, .html (одна страница для браузера), .pdf (для печати) или .zip, где каждая глава — свой TXT.")] = None,
                  edit: bool = False, review: Review = "off", parallel: int | None = None, chapters: Chapters = None,
                  batches: int | None = None, start_batch: int | None = None, auto_glossary: bool = True,
                  glossary: OptionalFile = None, save_glossary: OptionalFile = None, config: OptionalFile = None,
                  state: OptionalFile = None, encoding: str | None = None, txt_map: OptionalFile = None,
                  overwrite: Annotated[bool, Field(description="Разрешить замену существующих файлов результата.")] = False,
                  retry_kept_drafts: RetryDrafts = False,
                  proofreading: Annotated[bool, Field(description=(
                      "Собрать адресную сводку вычитки перевода; строки приходят в proofreading_items статуса."))] = False,
                  mend: Annotated[bool, Field(description=(
                      "Сразу исправить явные ошибки перевода: имя не по глоссарию, сменившийся род героя, слово латиницей, оборванную фразу. "
                      "По одному запросу на абзац; остальное приходит в proofreading_items."))] = False,
                  max_total_calls: Annotated[int | None, Field(description=(
                      "Общий лимит запросов для этого кеша, сохраняется между запусками; -1 снимает его. Меняйте только "
                      "по решению пользователя."))] = None,
                  wait_for_limit: WaitForLimit = False, leave_failed: LeaveFailed = False,
                  character_notes: CharacterNotes = False, fresh_context: FreshContext = False,
                  skip_site_lines: SkipSiteLines = False,
                  fix: Annotated[str | None, Field(description=(
                      "Фраза из одного абзаца готового перевода: заново переводится только этот абзац. Остальные "
                      "параметры те же, что при переводе; для замены книги нужен overwrite=true."))] = None,
                  unfix: Annotated[str | None, Field(description="Фраза из абзаца, которому вернуть прежний перевод.")] = None,
                  remark: Annotated[str | None, Field(description="Замечание к абзацу из fix: что исправить.")] = None,
                  fix_text: Annotated[str | None, Field(description=(
                      "Готовый текст абзаца из fix вместо нового перевода; модель не вызывается."))] = None,
                  fix_file: Annotated[OptionalFile, Field(description=(
                      "Файл UTF-8 с исправлениями нескольких абзацев: в строке «фраза => замечание» или "
                      "«фраза := свой текст». Или таблица save_pairs, где изменён перевод."))] = None,
                  bilingual: Bilingual = False, name_list: NameList = False,
                  cover: Annotated[str | None, Field(description=(
                      "Обложка: абсолютный путь к JPEG или PNG. Только для книги другого формата, например EPUB из TXT."))] = None,
                  spread: Spread = False,
                  rename: Annotated[dict[str, str] | None, Field(description=(
                      "Заменить имена во всей готовой книге, во всех падежах и без запросов к модели: {\"Чен Вей\": \"Чэнь Вэй\"}. "
                      "Замена запоминается, пустая строка её отменяет. Остальные параметры те же, что при переводе, и нужен "
                      "overwrite=true."))] = None,
                  fixes: Annotated[list[dict[str, str]] | None, Field(description=(
                      "Исправить несколько абзацев за один запуск, без файла: список {phrase, remark} или {phrase, text}. "
                      "Из строки proofreading_items подходят original_excerpt как phrase и её remark. Каждый абзац с remark — "
                      "один запрос."))] = None,
                  series: Series = None, save_pairs: SavePairs = None, until_chapter: UntilChapter = None, max_cost: MaxCost = None,
                  footnotes: WithFootnotes = False,
                  mend_of: Annotated[list[str] | None, Field(description=(
                      "Кроме явных ошибок перевести заново и сомнительные места этих видов: meaning_changed, number_changed, speech_lost, unverified. "
                      "Новый текст принимается, если сомнение исчезло. По запросу на абзац, не больше 50 за запуск."))] = None,
                  title: Annotated[str | None, Field(description="Название книги по-русски. Только для книги другого формата, например EPUB из TXT.")] = None,
                  author: Annotated[str | None, Field(description="Автор книги. Только для книги другого формата, например EPUB из TXT.")] = None,
                  beside: Annotated[list[str] | None, Field(description=(
                      "Другие пробы этой книги TXT, таблицы save_pairs или готовые переводы в TXT, EPUB, FB2, абсолютные пути: их перевод встанет под каждым "
                      "абзацем пробы, чтобы сравнить модели или настройки. Только для action=sample."))] = None,
                  from_chapter: FromChapter = None, ready: Ready = None, edit_ready: EditReady = False,
                 model: OneModel = None, reasoning: Reasoning = None, style: Style = None, fandom: Fandom = None,
                  ) -> dict[str, Any]:
        """Запустить в фоне перевод книги (translate), пробу (sample) или сбор глоссария (glossary).

        Возвращает job_id сразу; ход и итог показывает job_status. Запуск тратит лимиты подписки или деньги по
        ключу API, поэтому сначала покажите пользователю план из estimate."""
        return guarded(lambda: tools.start_job(action, book, provider, output, edit, review, parallel, chapters,
                                               batches, start_batch, auto_glossary, glossary, save_glossary, config,
                                               state, encoding, txt_map, max_calls, overwrite, retry_kept_drafts,
                                               proofreading, max_total_calls, wait_for_limit, leave_failed,
                                               character_notes, fresh_context, skip_site_lines, fix, unfix, remark, fix_text, fix_file, bilingual, fixes, name_list, mend, cover, spread, rename, series, save_pairs,
                                               until_chapter, max_cost, footnotes, mend_of, title, author, beside, from_chapter, ready, edit_ready,
                                              own={"model": model, "reasoning": reasoning, "style": style, "fandom": fandom}))

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True))
    def translate_text(text: PassageText, provider: Provider, max_calls: int | None = None, edit: bool = False,
                       review: Review = "off",
                       glossary: OptionalFile = None, config: OptionalFile = None,
                       auto_glossary: bool = False, wait_for_limit: WaitForLimit = False, max_cost: MaxCost = None,
                       model: OneModel = None, reasoning: Reasoning = None, style: Style = None, fandom: Fandom = None) -> dict[str, Any]:
        """Перевести отрывок текста в фоне. Перевод появится в поле text ответа job_status."""
        return guarded(lambda: tools.translate_text(text, provider, edit, review, glossary, config, auto_glossary,
                                                    max_calls, wait_for_limit, max_cost,
                                                     own={"model": model, "reasoning": reasoning, "style": style, "fandom": fandom}))

    @server.tool(annotations=read_only)
    def job_status(job_id: str, since: Annotated[int, Field(
            description="Показать сообщения начиная с этого номера (next_since прошлого ответа).")] = 0,
                   rows_since: Annotated[int, Field(description=(
                       "Показать пары пробы и строки вычитки начиная с этой (next_rows_since прошлого ответа)."))] = 0,
                   rows_kind: Annotated[str | None, Field(description=(
                       "Какие строки вычитки показать: attention — только места, которые стоит проверить, или один вид из "
                       "proofreading.kinds, например gender_changes. По умолчанию все."))] = None,
                   ) -> dict[str, Any]:
        """Состояние фонового задания: running, done, failed или cancelled, прогресс, файлы результата, сообщения."""
        return guarded(lambda: tools.job_status(job_id, since, rows_since, rows_kind))

    @server.tool(annotations=read_only)
    def list_jobs() -> dict[str, Any]:
        """Фоновые задания этого сервера, новые первыми."""
        return guarded(tools.list_jobs)

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False))
    def cancel_job(job_id: str) -> dict[str, Any]:
        """Остановить фоновое задание. Полученные ответы остаются в кеше, и следующий запуск продолжит с места остановки."""
        return guarded(lambda: tools.cancel_job(job_id))

    @server.tool(annotations=read_only)
    def read_pairs(path: Annotated[str, Field(description="Абсолютный путь к таблице, которую создал save_pairs.")],
                   find: Annotated[str | None, Field(description="Только абзацы с этими словами, русскими или китайскими.")] = None,
                   since: Annotated[int, Field(description="С какой строки продолжить (next_since прошлого ответа).")] = 0,
                   other: Annotated[str | None, Field(description=(
                       "Другой перевод той же книги, таблица или сама книга в TXT, EPUB, FB2: останутся абзацы, которые звучат иначе, с полем other."))] = None,
                   ) -> dict[str, Any]:
        """Прочитать готовый перевод рядом с оригиналом, по абзацам: глава, оригинал, перевод.

        Абзац с ошибкой исправляет start_job: original подходит как fix или как phrase в fixes. Если у строки есть phrase,
        таких абзацев несколько, и называть нужно её."""
        return guarded(lambda: tools.read_pairs(path, find, since, other))

    @server.tool(annotations=read_only)
    def read_glossary(path: Annotated[str, Field(description="Абсолютный путь к глоссарию: JSON, таблица CSV или XLSX.")]) -> dict[str, Any]:
        """Прочитать и проверить глоссарий."""
        return guarded(lambda: tools.read_glossary(path))

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False))
    def update_glossary(path: Annotated[str, Field(description="Абсолютный путь к JSON-глоссарию; создаётся, если его нет.")],
                        set: Annotated[dict[str, Any] | None, Field(description=(
                            "Записи для добавления или замены: «китайский» → «русский» или объект с полями ru, forms, "
                            "aliases, strict, note — пояснение для модели: кто это, пол, манера речи, и footnote — сноска для читателя."))] = None,
                        remove: Annotated[list[str] | None, Field(description="Термины для удаления.")] = None,
                        ) -> dict[str, Any]:
        """Добавить, заменить или удалить записи глоссария. Файл сохраняется, только если весь глоссарий корректен."""
        return guarded(lambda: tools.update_glossary(path, set, remove))

    return server


def main(argv: list[str] | None = None) -> int:
    from .console import configure_output
    from .cli_messages import russian_argparse

    with russian_argparse():
        parser = argparse.ArgumentParser(
            prog="ai-translator-mcp",
            description="MCP-сервер ai-translator для Claude и других клиентов MCP. Работает по stdio.",
        )
        parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
        parser.parse_args(argv)
    try:
        import mcp  # noqa: F401
    except ImportError:
        configure_output()
        print(MCP_MISSING, file=sys.stderr)
        return 1
    translator = Translator()
    server = build_server(translator)
    try:
        server.run("stdio")
    except KeyboardInterrupt:
        pass
    finally:
        translator.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
