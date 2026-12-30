import argparse
import io
import json
import math
import os
import re
import shutil
import signal
import sqlite3
import stat
import sys
import threading
import traceback
import zipfile
import zlib
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack, closing, suppress
from datetime import datetime
from difflib import get_close_matches
from functools import partial
from itertools import filterfalse
from pathlib import Path
from tempfile import TemporaryFile
from time import monotonic, time
from typing import IO, Any, Iterator, NoReturn, TextIO

from lxml import etree

from dataclasses import replace

from . import __version__
from .awake import awake
from .comparison import Earlier, side_by_side, tally
from .alone import OwnCheck
from .checking import PLACES, Check, bilingual, place_text, read_paragraphs, seen_places
from .config import DEFAULT_MODELS, MAX_PARALLEL, STYLES, load_config, overridden
from .cli_messages import russian_argparse
from .console import configure_output, counted
from .footnotes import Footnotes
from .formats import Book, chapter_breaks_in_numbers, chapter_revision, chapter_selection, missing_book, read_book, read_chapters, repeated_passages
from .glosses import explained
from .languages import other_original, translated_beside, why_no_chinese
from .markup import HAN
from .names import name_doubts
from .mending import MENDABLE, mend
from .numerals import NUMBER, _integer
from .name_list import NAME_LIST_TITLE, name_lines
from .pace import Pace, rough_time
from .pairs import TABLES, book_pairs, book_paragraphs, read_pairs, translated_title, write_pairs
from .paths import BOOK_FORMATS, book_suffix, default_output, output_suffixes
from .phrases import SHOWN as WORN_SHOWN
from .places_page import Doubt, write_page
from .posix_job import SUPERVISOR_FLAG
from .prices import PAID_PROVIDERS, Tokens, cost, dollars, expected_cost, price_note, price_of
from .pipeline import (
    CYRILLIC, INVALID_TEXT, STAGE_NAMES, BudgetExceeded, CacheMiss, Glossary, Group, ParagraphFailed, RejectedAnswer, Requests, SamplePair, batches, billed_tokens, book_positions, cached_answers, chapter_breaks, chapter_lane_count, default_state_path, lane_count, expand_glossary, extract, glossary_batches, glossary_notes, load_glossary, open_state,
    opening_chapters,
    open_state_readonly, read_request_budget, state_for_reading, translate,
)
from .printing import NEEDS_QT, can_print
from .realia import term_of_user
from .ready import read_ready
from .renaming import Renames, parse_rename
from .series import add_names, begin, begun_with, load_series, rename_names, with_names
from .fixes import UNFIXED, Fixes, Wish, read_wishes, saved_fixes, saved_renames, write_doubts, write_wishes
from .term_table import GLOSSARY_FILES, write_glossary
from .txt_reading import read_txt_document, typed_text
from .webpage import PAGE_SUFFIXES
from .joining import is_archive, join_archive, join_folder, joined_name, named_by, pictures_of, shelf, whole_books
from .drawn import book_cover, own_pictures
from .ebook import cover_beside, read_cover
from .uniting import books_in, files_of, holds_chapters, names_apart, renamed, tidied, unite, untidy, volumes, without_original, without_site_lines
from .errors import archive_error, decode_error, json_error, os_error, sqlite_error, xml_error
from .excerpts import snippet
from .proofreading import Proofreading
from .provider import AuthenticationError, ProviderError, ProviderRefusal, TransientProviderError, UsageLimit
from .publication import check_publication, output_path, recover_outputs, validate_job_paths, write_outputs


# Parallel chapters report progress and retries from worker threads, and main() reports the outcome: one lock
# keeps every line whole.
_OUTPUT_LOCK = threading.RLock()


class UsageError(ValueError):
    """Options that cannot be combined. Like a syntax error of the command, it exits with code 2."""


class _Terminated(KeyboardInterrupt):
    """SIGTERM or SIGHUP, handled like Ctrl+C so the run stops cleanly and reports its totals."""


# A character of the font that only the site has, or the sign of one that was lost.
_NO_CHARACTER = re.compile("[\ue000-\uf8ff\ufffd\U000f0000-\U0010fffd]")
LOST_ENOUGH = 3
# From this many batches on, a plan suggests to begin with about so many of them.
LONG_BOOK, FIRST_BATCHES = 200, 40
# Openings of paragraphs left in Chinese that one message lists; the proofreading report has them all.
LEFT_SHOWN = 10
SITE_LINES_SHOWN = 3
# The chapters with the most doubts that the report names.
WORST_CHAPTERS = 3
# Places of the book in a sample with --spread.
SPREAD_BATCHES = 3
NAME_DOUBTS_SHOWN = 5
# A character with this many slips is better described to the model than mended place by place.
UNSURE_GENDER = 3

_PROVIDER_NAMES = {"codex": "Codex", "claude-code": "Claude Code", "antigravity": "Antigravity"}

def no_chinese(args: argparse.Namespace) -> str:
    """What the book has instead of Chinese text, when it can be told."""
    try:
        return why_no_chinese(item.text for item in read_paragraphs(args.input, args.encoding))
    except (ValueError, LookupError, EOFError, OSError, zipfile.BadZipFile, zlib.error):
        return ""


def _emit(event: str, message: str, **fields) -> None:
    with _OUTPUT_LOCK:
        print(json.dumps({"event": event, "message": message, **fields}, ensure_ascii=False), flush=True)


_FIRST_STEPS = """Литературный перевод книг с китайского на русский. С чего начать:

  ai-translator doctor --provider claude-code   проверить вход; ещё есть codex, antigravity, openai-api, anthropic-api
  ai-translator sample "книга.epub"             перевести начало и посмотреть, нравится ли
  ai-translator translate "книга.epub"          перевести книгу; остановить и продолжить можно в любой момент
  ai-translator check "книга.epub" "перевод.epub"   сверить готовый перевод с оригиналом, без модели

Все команды: ai-translator --help. Параметры одной: ai-translator translate --help.
"""


class _Parser(argparse.ArgumentParser):
    json_events = False
    given: Sequence[str] = ()

    def error(self, message: str) -> NoReturn:
        # «translate --hlep» lacks a book, but the slip in the option is what the person has to see.
        slips = [word for word in _Parser.given if word.startswith("--") and len(word) > 2 and not self._known(word.partition("=")[0])]
        if message.startswith("не хватает") and slips:
            message += f". Неизвестные аргументы: {' '.join(slips)}"
            if close := get_close_matches(slips[0], self._option_string_actions, 1, 0.75):
                message += f". Может быть, {close[0]}?"
        # Programs reading --json-events get the error as an event; the usage text still goes to stderr.
        if _Parser.json_events:
            try:
                _emit("usage_error", f"Ошибка команды: {message}")
            except OSError:
                pass
        super().error(message)

    def _known(self, option: str) -> bool:
        return any(name.startswith(option) for name in self._option_string_actions)

    # The parser of every command, for the hints about options that belong to another one.
    commands: Mapping[str, argparse.ArgumentParser] = {}

    def parse_args(self, args=None, namespace=None):
        given = sys.argv[1:] if args is None else list(args)
        if self.commands and not given:
            self.exit(2, _FIRST_STEPS)
        if self.commands and given[0] == "help":
            given = [*(word for word in given[1:2] if word in self.commands), "--help"]
        if self.commands and not given[0].startswith("-") and given[0] not in self.commands:
            self.error(self._unknown(given[0]))
        _Parser.given = given[1:]
        found, extra = self.parse_known_args(given, namespace)
        if extra:
            self.error(f"неизвестные аргументы: {' '.join(extra)}" + self._hint(getattr(found, "command", None), extra))
        return found

    def _unknown(self, word: str) -> str:
        """What to write in place of the first word that is no command."""
        if Path(word).suffix or os.sep in word or Path(word).exists():
            return f'перед книгой нужна команда. Чтобы перевести её: ai-translator translate "{word}"'
        close = get_close_matches(word, self.commands, 1, 0.6)
        return f"неизвестная команда {word!r}." + (f" Может быть, {close[0]}?" if close else "") + f" Команды: {', '.join(self.commands)}."

    def _hint(self, command: str | None, extra: list[str]) -> str:
        """Where an option that this command does not take belongs, or how it is really spelled."""
        hints = []
        for option in dict.fromkeys(word.partition("=")[0] for word in extra if word.startswith("--")):
            owners = [name for name, parser in self.commands.items() if option in parser._option_string_actions]
            if owners:
                hints.append(f" Параметр {option} есть у {'команды' if len(owners) == 1 else 'команд'} {', '.join(owners)}.")
            elif command is not None and command in self.commands and (close := get_close_matches(option, self.commands[command]._option_string_actions, 1, 0.75)):
                hints.append(f" Может быть, {close[0]}?")
        return "." + "".join(hints) if hints else ""


def _chapter_reference(value: str) -> tuple[int, str | None]:
    number, separator, revision = value.partition("@")
    try:
        chapter = int(number)
    except ValueError:
        raise argparse.ArgumentTypeError("Укажите номер главы или идентификатор из оглавления.") from None
    if chapter < 1:
        raise argparse.ArgumentTypeError("Номер главы начинается с 1.")
    if separator and not re.fullmatch(r"[0-9a-f]{16}", revision):
        raise argparse.ArgumentTypeError("Скопируйте идентификатор главы целиком из оглавления.")
    return chapter, revision if separator else None


# What people call the providers by.
_SHORT_NAMES = {"claude": "claude-code", "chatgpt": "codex", "gpt": "codex", "openai": "openai-api", "gemini": "antigravity", "google": "antigravity",
                "anthropic": "anthropic-api"}


def _provider(value: str) -> str:
    return _SHORT_NAMES.get(value.casefold(), value.casefold())


def _doubt_kinds(value: str) -> frozenset[str]:
    kinds = frozenset(part.strip() for part in value.split(",") if part.strip())
    if not kinds or kinds - Proofreading.ATTENTION.keys():
        unknown = ", ".join(sorted(kinds - Proofreading.ATTENTION.keys())) or "ничего"
        raise argparse.ArgumentTypeError(f"Такого вида замечаний нет: {unknown}. Есть: {', '.join(Proofreading.ATTENTION)}.")
    return kinds


class _Chapters(argparse.Action):
    """--chapters 5-10 stands for --from-chapter 5 --until-chapter 10."""

    def __call__(self, parser: argparse.ArgumentParser, namespace: argparse.Namespace, values: object, option_string: str | None = None) -> None:
        found = re.fullmatch(r"\s*([0-9]*)\s*([-–—:]?)\s*([0-9]*)\s*", str(values))
        first, last = ((int(number) if number else None) for number in found.group(1, 3)) if found is not None else (None, None)
        if found is None or first is last is None or 0 in (first, last) or first is not None and last is not None and first > last:
            parser.error(f"параметр --chapters: {values} — не промежуток глав. Пишите 5-10, 5- или 7.")
        namespace.from_chapter = first
        namespace.until_chapter = last if found[2] else first


def _positive(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("Укажите целое число.") from None
    if number < 1:
        raise argparse.ArgumentTypeError("Число должно быть не меньше 1.")
    return number


def _read_chapter_file(path: Path) -> tuple[list[int], str]:
    try:
        data = json.loads(typed_text(path))
    except UnicodeDecodeError:
        raise ValueError(f"Файл выбора глав {path} должен быть в кодировке UTF-8.") from None
    except json.JSONDecodeError as exc:
        raise ValueError(f"Не удалось прочитать JSON выбора глав: файл {path} {json_error(exc)}.") from exc
    if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError("Версия файла выбора глав не поддерживается. Ожидается version: 1.")
    numbers, revision = data.get("chapters"), data.get("revision")
    if not isinstance(numbers, list) or not numbers or any(type(n) is not int or n < 1 for n in numbers):
        raise ValueError("Файл выбора глав должен содержать непустой список положительных целых номеров в chapters.")
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{64}", revision):
        raise ValueError("В файле выбора глав требуется полная ревизия оглавления в revision.")
    return numbers, revision


def _parser() -> argparse.ArgumentParser:
    # A fixed name keeps usage and --version readable when the CLI runs as python -m ai_translator.
    parser = _Parser(prog="ai-translator", description="Литературный перевод книг с китайского на русский.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="КОМАНДА")
    doctor = commands.add_parser("doctor", help="Проверить вход у провайдера без перевода.")
    doctor.add_argument("--provider", choices=(*DEFAULT_MODELS, "all"), type=_provider, default="codex",
                        help="Провайдер для проверки входа (по умолчанию codex); all проверяет всех по очереди.")
    doctor.add_argument("--json-events", action="store_true", help="Вывод событий в формате JSON Lines.")
    join = commands.add_parser("join", help="Собрать главы TXT, страницы HTML или документы Word в одну книгу TXT.")
    join.add_argument("folder", type=Path, nargs="+", metavar="ПАПКА", help="Папка или архив ZIP, где каждая глава лежит в своём файле TXT, HTML или DOCX, либо одна книга DOCX, RTF, ODT, PDF, MOBI или AZW3. "
                      "Файлы с главами можно перечислить и сами: они встанут по номерам.")
    join.add_argument("-o", "--output", type=Path, metavar="ФАЙЛ", help="Итоговый TXT (по умолчанию рядом с папкой).")
    join.add_argument("--encoding", metavar="КОДИРОВКА", help="Явная кодировка файлов.")
    join.add_argument("--force", action="store_true", help="Разрешить замену итогового файла.")
    join.add_argument("--json-events", action="store_true", help="Вывод событий в формате JSON Lines.")
    check = commands.add_parser("check", help="Сверить готовый перевод с оригиналом без обращения к модели.",
                                description="Сверить любой готовый перевод с китайским оригиналом: числа, имена вещей, отрицания, потерянные абзацы. "
                                            "Модель не нужна, поэтому проверка бесплатна.")
    check.add_argument("original", type=Path, metavar="ОРИГИНАЛ", help="Китайская книга TXT, EPUB, FB2, FB2.ZIP, DOCX, RTF, ODT, MD, HTML, PDF, MOBI, AZW3 либо папка с главами.")
    check.add_argument("translation", type=Path, nargs="?", metavar="ПЕРЕВОД",
                       help="Её русский перевод в любом из этих форматов. Если оригинала нет, укажите один перевод: проверятся согласование слов, имена, род героев и главы. Двуязычная книга сверится со своим же оригиналом.")
    check.add_argument("-o", "--output", type=Path, metavar="ФАЙЛ", help="Сохранить список мест, а не печатать его: TXT, HTML, XLSX или CSV.")
    check.add_argument("--encoding", metavar="КОДИРОВКА", help="Явная кодировка TXT с оригиналом.")
    check.add_argument("--glossary", type=Path, metavar="ФАЙЛ", help="Глоссарий, по которому сверить имена и термины.")
    check.add_argument("--seen", type=Path, metavar="СПИСОК", help="Прежний список мест, сохранённый через -o в TXT, XLSX или CSV: показать только новые места.")
    check.add_argument("--save-glossary", type=Path, metavar="ФАЙЛ", help="Сохранить глоссарий с именами, найденными в переводе: JSON, XLSX или CSV.")
    check.add_argument("--save-pairs", type=Path, metavar="ФАЙЛ", help="Сохранить таблицу «оригинал и перевод» по абзацам: XLSX, CSV или TMX.")
    check.add_argument("--force", action="store_true", help="Разрешить замену существующих файлов.")
    check.add_argument("--json-events", action="store_true", help="Вывод событий в формате JSON Lines.")
    unite = commands.add_parser("unite", help="Соединить готовые книги в одну, собрать книгу из переведённых глав или сохранить её в другом формате.",
                                description="Соединить готовые книги в одну, в порядке, в котором они указаны. Тома, где главы считаются заново, получают свои "
                                            "заголовки, а части одного романа просто продолжают друг друга. Одна книга сохраняется в другом формате. Модель не нужна.")
    unite.add_argument("books", type=Path, nargs="+", metavar="КНИГА", help="Книги EPUB, FB2, FB2.ZIP, TXT, DOCX и других читаемых форматов либо папка с ними или с главами одной книги.")
    unite.add_argument("-o", "--output", type=Path, metavar="ФАЙЛ", required=True, help=f"Итоговая книга: {', '.join(BOOK_FORMATS)}.")
    unite.add_argument("--title", metavar="НАЗВАНИЕ", help="Название общей книги.")
    unite.add_argument("--author", metavar="АВТОР", help="Автор общей книги.")
    unite.add_argument("--cover", type=Path, metavar="ФАЙЛ", help="Обложка JPEG или PNG вместо той, что в книгах.")
    unite.add_argument("--chapters-per-file", type=_positive, metavar="ЧИСЛО", help="Разделить книгу на файлы по столько глав: книга.1-200.epub, книга.201-400.epub.")
    unite.add_argument("--rename", action="append", default=[], metavar="ИМЯ=ИМЯ",
                       help="Заменить имя во всей книге, во всех падежах: \"Чен Вей=Чэнь Вэй\". Так тома разных переводчиков называют героя одинаково. Параметр можно повторять.")
    unite.add_argument("--tidy", action="store_true", help="Привести в порядок чужой перевод: тире в репликах, кавычки «ёлочки», пробелы, многоточия, опечатки и абзацы, разорванные посреди фразы. Строки сайта вроде «Спасибо за главу!» убираются.")
    unite.add_argument("--without-original", action="store_true", help="Убрать из двуязычной книги абзацы на китайском.")
    unite.add_argument("--force", action="store_true", help="Разрешить замену существующего файла.")
    unite.add_argument("--json-events", action="store_true", help="Вывод событий в формате JSON Lines.")
    for command, help_text in (
        ("translate", "Перевести книгу TXT, EPUB, FB2, FB2.ZIP, DOCX, RTF, ODT, MD, HTML, PDF, MOBI или AZW3 либо папку с главами."),
        ("sample", "Перевести начало книги и сохранить двуязычный TXT для оценки."),
        ("glossary", "Подготовить редактируемый глоссарий: JSON, XLSX или CSV."),
        ("inspect", "Показать число блоков и пакетов без обращения к модели."),
    ):
        # The usage line would name forty options; the list below it has them by subject, as the window does.
        sub = commands.add_parser(command, help=help_text, usage="%(prog)s [параметры] КНИГА", description=help_text)
        book, names, quality, place, finished, output, run = (sub.add_argument_group(title) for title in (
            "исходная книга", "имена и термины", "модель и качество", "что взять", "готовая книга", "результат", "ход работы"))
        output.add_argument("--json-events", action="store_true", help="Вывод событий в формате JSON Lines.")
        book.add_argument("input", type=Path, metavar="КНИГА", help="Исходный TXT, EPUB, FB2 или FB2.ZIP. Из DOCX, RTF, ODT, MD, HTML, PDF, MOBI, AZW3, папки или архива с главами рядом сохраняется TXT, и переводится он.")
        quality.add_argument("--config", type=Path, metavar="ФАЙЛ", help="Файл параметров TOML.")
        book.add_argument("--encoding", metavar="КОДИРОВКА", help="Явная кодировка входного TXT.")
        book.add_argument("--txt-map", type=Path, metavar="ФАЙЛ", help="JSON-карта ручных границ TXT.")
        names.add_argument("--glossary", type=Path, metavar="ФАЙЛ", help="Глоссарий с утверждёнными соответствиями: JSON, таблица CSV или XLSX, строки «термин = перевод».")
        names.add_argument("--series", type=Path, metavar="ФАЙЛ", help="Общие имена томов одной серии в JSON: каждый переведённый том "
                           "дополняет файл, следующий берёт имена из него. Для первого тома файла может не быть.")
        names.add_argument("--character-notes", action="store_true",
                         help="При сборе терминов записывать пол, возраст и манеру речи героев, чтобы перевод их учитывал.")
        book.add_argument("--skip-site-lines", action="store_true",
                         help="Убрать из книги строки, добавленные сайтом: «本章完», адреса, просьбы о голосах, а из TXT и повторённые главы.")
        run.add_argument("--state", type=Path, metavar="ФАЙЛ", help="Путь к SQLite-кешу ответов.")
        if command != "glossary":
            names.add_argument("--no-auto-glossary", action="store_true", help="Пропустить сбор терминов.")
            quality.add_argument("--edit", action="store_true", help="Включить литературную редактуру.")
            review = quality.add_mutually_exclusive_group()
            review.add_argument("--review-edits", action="store_true",
                                help="Сверить черновик и редактуру с оригиналом. Требуется --edit.")
            review.add_argument("--repair-review", action="store_true",
                                help="Сверить все пакеты и разрешить исправление общих ошибок. Требуется --edit.")
            quality.add_argument("--fresh-context", action="store_true",
                             help="Запрашивать пакет заново и тогда, когда изменился только перевод перед ним.")
            run.add_argument("--leave-failed", action="store_true",
                             help="Оставлять на китайском абзац, который не удалось перевести или от которого "
                                  "отказался провайдер, и продолжать.")
            quality.add_argument("--retry-kept-drafts", action="store_true",
                             help="Снова запросить редактуру и сверку пакетов, для которых сохранён черновик. Требуется --edit.")
        quality.add_argument("--provider", choices=DEFAULT_MODELS, type=_provider, help="Переопределить провайдера.")
        quality.add_argument("--model", action="append", default=[], metavar="МОДЕЛЬ",
                             help="Модель вместо указанной в профиле: для всех этапов или для одного, например edit=claude-opus-5-6. "
                                  "Этапы: glossary, translate, edit, review. Параметр можно повторять.")
        quality.add_argument("--reasoning", action="append", default=[], metavar="УРОВЕНЬ",
                             help="Уровень рассуждения, так же для всех этапов или для одного: high, translate=medium.")
        quality.add_argument("--style", metavar="ТЕКСТ", help=f"Пожелания к стилю своими словами или название готового: {', '.join(STYLES)}.")
        quality.add_argument("--fandom", metavar="НАЗВАНИЕ", help="Фэндом, имена и термины которого модель должна знать.")
        if command == "glossary":
            # The terms are gathered one batch at a time; N only splits the book as the translation will.
            run.add_argument("--parallel", type=int, metavar="N",
                             help=f"Делить книгу на пакеты так же, как перевод с --parallel N (1–{MAX_PARALLEL}), "
                                  "чтобы перевод взял собранные термины из кеша.")
        else:
            run.add_argument("--parallel", type=int, metavar="N",
                             help=f"Переводить до N глав одновременно (1–{MAX_PARALLEL}). При N > 1 каждая глава "
                                  "начинается с китайского контекста вместо русского перевода предыдущей.")
        if command != "sample":
            place.add_argument("--until-chapter", type=_positive, metavar="N",
                               help="Взять только первые N глав из списка inspect --list-chapters. Остальное можно перевести потом: "
                                    "готовые главы возьмутся из кеша.")
            place.add_argument("--from-chapter", type=_positive, metavar="N",
                               help="Начать с главы N, а не с первой: для книги, которую вы уже дочитали до этого места. Вместе с --until-chapter "
                                    "берутся главы с N по M.")
            place.add_argument("--chapters", action=_Chapters, metavar="N-M",
                               help="То же одним параметром: --chapters 5-10 берёт главы с пятой по десятую, 5- с пятой до конца, 7 одну седьмую.")
        if command in ("sample", "inspect"):
            chapters = place.add_mutually_exclusive_group()
            chapters.add_argument("--chapter", type=_chapter_reference, action="append", metavar="N[@РЕВИЗИЯ]",
                                  help="Выбрать главу по идентификатору из inspect или номеру. Можно повторить.")
            chapters.add_argument("--chapter-file", type=Path, metavar="JSON",
                                  help="Выбрать главы из JSON с полями version (1), chapters и revision.")
            place.add_argument("--chapter-revision", metavar="РЕВИЗИЯ", help=argparse.SUPPRESS)
            place.add_argument("--batches", type=_positive, metavar="ЧИСЛО", help="Сколько пакетов взять для пробы по пакетам (по умолчанию 1).")
            place.add_argument("--start-batch", type=_positive, metavar="НОМЕР", help="Номер первого пакета пробы по пакетам (по умолчанию 1).")
            place.add_argument("--spread", action="store_true", help="Взять пакеты пробы из разных мест книги: "
                             f"начала, середины и конца (по умолчанию {SPREAD_BATCHES}).")
        if command == "sample":
            output.add_argument("--beside", type=Path, action="append", default=[], metavar="ФАЙЛ",
                                  help="Поставить под каждым абзацем и его перевод из другой пробы TXT, таблицы --save-pairs или готового "
                                       "перевода книги в TXT, EPUB, FB2, чтобы сравнить модели или настройки. Параметр можно повторять.")
        if command in ("translate", "inspect"):
            quality.add_argument("--ready", type=Path, metavar="ФАЙЛ",
                                 help="Взять готовые абзацы из чужого или прежнего перевода этой книги в любом формате, хотя бы и неполного, или из таблицы "
                                      "--save-pairs. Модель переведёт только остальное, имена возьмутся из готовой части.")
            quality.add_argument("--edit-ready", action="store_true", help="Отредактировать и готовые абзацы. Требуются --ready и --edit.")
        if command == "inspect":
            place.add_argument("--for", dest="operation", choices=("translate", "sample", "glossary"),
                             default="translate", help="Действие для расчёта запросов (по умолчанию translate).")
            place.add_argument("--list-chapters", action="store_true", help="Показать только список глав без чтения кеша.")
            place.add_argument("--sample-boundaries", action="store_true",
                             help="Показать только границы пробы без чтения кеша.")
            finished.add_argument("--save-fixes", type=Path, metavar="ФАЙЛ",
                             help="Сохранить исправленные абзацы списком для --fix-file, например для другого компьютера.")
            continue
        if command in ("translate", "sample"):
            quality.add_argument("--proofreading", action="store_true", help="Вывести адресную сводку: места, которые стоит проверить."
                                 + (" С --partial — по готовой части книги." if command == "translate" else ""))
        if command == "translate":
            quality.add_argument("--save-doubts", type=Path, metavar="ФАЙЛ",
                             help="Сохранить места, которые стоит проверить, списком для --fix-file или страницей HTML для браузера. Требуется --proofreading.")
            quality.add_argument("--doubts-of", type=_doubt_kinds, metavar="ВИДЫ",
                             help="Оставить в списке --save-doubts только эти виды через запятую: " + ", ".join(Proofreading.ATTENTION) + ".")
            quality.add_argument("--mend", action="store_true",
                             help="После перевода исправить явные ошибки: имя не по глоссарию, сменившийся род героя, слово латиницей, оборванную фразу. "
                                  "По одному запросу на абзац. Включает --proofreading.")
            quality.add_argument("--mend-of", type=_doubt_kinds, metavar="ВИДЫ",
                             help="То же для сомнительных мест этих видов: " + ", ".join(MENDABLE) + ". Новый текст принимается, если сомнение исчезло. Включает --mend.")
            finished.add_argument("--partial", action="store_true",
                             help="Сохранить уже переведённую часть книги из кеша без запросов к модели. "
                                  "Остальной текст останется на китайском.")
            finished.add_argument("--footnotes", action="store_true",
                                  help="Пояснить сноской меры, титулы и предметы, которые перевод называет по-китайски: «шичэнь», «ли», «сюцай». "
                                       "Сноска стоит у первого упоминания. Новых запросов нет.")
            names.add_argument("--name-list", action="store_true",
                             help="Добавить в конец книги главу «Имена и термины» по глоссарию, с пояснением слов вроде «шичэнь». Новых запросов нет.")
            finished.add_argument("--cover", type=Path, metavar="ФАЙЛ",
                             help="Обложка JPEG или PNG для книги другого формата, например EPUB из TXT.")
            finished.add_argument("--title", metavar="НАЗВАНИЕ", help="Название книги другого формата, например EPUB из TXT, если оно не в первых строках или переведено иначе.")
            finished.add_argument("--author", metavar="АВТОР", help="Автор книги другого формата, например EPUB из TXT.")
            finished.add_argument("--bilingual", action="store_true",
                             help="Поставить под каждым абзацем перевода китайский оригинал. Готовый перевод берётся из кеша.")
            finished.add_argument("--save-pairs", type=Path, metavar="ФАЙЛ",
                             help="Сохранить таблицу XLSX, CSV или TMX: глава, абзац оригинала и его перевод. Готовый перевод берётся из кеша.")
            fix = finished.add_mutually_exclusive_group()
            fix.add_argument("--fix", metavar="ФРАЗА",
                             help="Перевести заново один абзац готовой книги с этой фразой, русской или китайской, и сохранить книгу. "
                                  "Новый текст запоминается для следующих запусков.")
            fix.add_argument("--fix-file", type=Path, metavar="ФАЙЛ",
                             help="Исправить несколько абзацев: в каждой строке «фраза => замечание» или «фраза := свой текст». "
                                  "Подходит и таблица --save-pairs, CSV, XLSX или TMX, где вы изменили перевод.")
            fix.add_argument("--unfix", metavar="ФРАЗА", help="Вернуть абзацу с этой фразой прежний перевод.")
            names.add_argument("--rename", action="append", default=[], metavar="ИМЯ=ИМЯ",
                             help="Заменить имя во всей готовой книге, во всех падежах и без новых запросов: \"Чен Вей=Чэнь Вэй\". "
                                  "Замена запоминается для следующих запусков, \"Чен Вей=\" её отменяет. Параметр можно повторять.")
            finished.add_argument("--remark", metavar="ТЕКСТ", help="Что исправить в абзаце. Требуется --fix.")
            finished.add_argument("--fix-text", metavar="ТЕКСТ",
                             help="Свой текст абзаца вместо нового перевода, без запроса к модели. Требуется --fix.")
        output.add_argument("-o", "--output", type=Path, metavar="ФАЙЛ", help="Путь к выходному файлу.")
        run.add_argument("--wait-for-limit", action="store_true",
                         help="Дождаться сброса лимита подписки и продолжить, если провайдер назвал его время. "
                              "Сбой сети или сервиса такой запуск тоже пережидает дольше, до двух часов.")
        run.add_argument("--max-calls", type=int, metavar="ЧИСЛО", help="Максимум новых запросов за запуск.")
        run.add_argument("--max-cost", type=float, metavar="ДОЛЛАРЫ", help="Остановиться, когда запросы этого запуска обойдутся в такую сумму. "
                         "Только для провайдеров с оплатой по ключу API.")
        total = run.add_mutually_exclusive_group()
        total.add_argument("--max-total-calls", type=int, metavar="ЧИСЛО", help="Сохранить общий лимит в SQLite. -1 снимает лимит.")
        total.add_argument("--tighten-total-calls", type=int, metavar="ЧИСЛО",
                           help="Ограничить общий расход и сохранить более строгий общий лимит, если он уже есть.")
        override = output.add_mutually_exclusive_group()
        override.add_argument("--force", action="store_true", help="Разрешить замену всех выходных файлов.")
        override.add_argument("--replace-existing", type=Path, action="append", default=[], metavar="ФАЙЛ",
                              help="Разрешить замену только указанного выходного файла. Можно повторить.")
        if command in ("translate", "sample"):
            names.add_argument("--save-glossary", type=Path, metavar="ФАЙЛ", help="Сохранить итоговый глоссарий: JSON, XLSX или CSV.")
        if command == "sample":
            output.add_argument("--sample-pairs", action="store_true",
                             help="Добавить пары оригинала и перевода в поток событий JSON (вместе с --json-events).")
            output.add_argument("--sample-versions", action="store_true",
                             help="Добавить в пары черновик, редактуру и выбор сверки. Требуются --sample-pairs и --edit.")
    parser.commands = commands.choices
    return parser


def _check_sign_in(provider: str) -> str:
    """What the check of a sign-in confirmed; a failed one raises the advice of the provider."""
    from .pipeline import provider_backend
    if provider_backend(provider, 20).check() is False:
        raise ProviderError("Antigravity не подтвердил вход при проверке без запроса к модели. "
                            "Запустите agy и войдите в личный аккаунт Google.")
    if provider == "openai-api":
        return "Переменная OPENAI_API_KEY задана. Проверка не обращалась к API."
    if provider == "anthropic-api":
        return "Вход в Claude API подтверждён списком моделей без отправки текста."
    return f"Вход через {_PROVIDER_NAMES.get(provider, provider)} подтверждён."


def _chapters_by_place(book: Book) -> Callable[[dict[str, Any]], int | None]:
    """What tells the number of the chapter by the section and the block of a proofreading row."""
    starts = sorted((section, start, end, number) for number, entry in enumerate(book.chapters, 1) for section, start, end in entry.spans)

    def chapter(row: dict[str, Any]) -> int | None:
        place = bisect_right(starts, (row["section"] - 1, row["block"] - 1, sys.maxsize)) - 1
        inside = place >= 0 and starts[place][0] == row["section"] - 1 and row["block"] - 1 < starts[place][2]
        return starts[place][3] if inside else None

    return chapter


def _text_of(source: Path, report: Callable[..., None], encoding: str | None = None) -> Path:
    """The TXT made of a PDF, a book of Kindle, a document or a folder with chapters: it is translated, corrected by hand and kept beside its cache."""
    document = source.resolve()
    book, many = joined_name(document), document.is_dir() or is_archive(document)
    if book.exists() and (not book.is_file() or not any(HAN.search(line) for line in read_txt_document(book, None, fingerprint=False).lines)):
        raise ValueError(f"Из «{document.name}» получился бы файл {book.name}, но рядом уже лежит другой с этим именем. "
                         f"Дайте тексту книги своё имя: ai-translator join \"{source}\" -o \"{book.stem}.zh.txt\".")
    if book.exists() and not many:
        report("notice", f"Взят текст, сохранённый раньше: {book.name}. Чтобы взять его из «{document.name}» заново, удалите этот файл.", error_stream=True, outputs=[])
        return book
    joined = join_archive(document, encoding) if is_archive(document) else join_folder(document, encoding) if many else join_folder(document.parent, None, [document])
    if many and whole_books(joined.files, encoding):
        raise ValueError(f"В папке «{document.name}» лежат отдельные книги: в каждой свои главы с первой. Переводите их по одной.")
    again = book.exists()
    joined = joined.like(book)
    added = joined.growth(book) if again else None
    if added == "":
        return book
    if again and added is None:
        # The reader may have corrected it by hand.
        report("notice", f"Взят текст, собранный раньше: {book.name}. С тех пор файлы в «{document.name}» изменились не только в конце. "
               f"Чтобы собрать книгу заново: ai-translator join \"{source}\" --force.", error_stream=True, outputs=[])
        return book
    write_outputs([(book, joined.write)], again)
    root = document if many else document.parent
    names = [str(path.relative_to(root)) for path in joined.files]
    said = f"Добавлены новые главы: {book.name}. Файлов теперь {len(names)}, последний «{names[-1]}»." if again else \
        f"Собрано файлов: {len(names)}, от «{names[0]}» до «{names[-1]}». Книга сохранена рядом: {book.name}. Переводиться будет она." if many else \
        f"Текст взят из файла «{document.name}» и сохранён рядом: {book.name}. Переводиться будет он."
    report("joined", said, error_stream=True, files=names, skipped=[str(path.relative_to(root)) for path in joined.skipped],
           copies=[str(path.relative_to(root)) for path in joined.copies], separate_books=False)
    return book


def _run(args: argparse.Namespace) -> None:
    printing = {"saved": False, "silent": False}

    def report(event: str, message: str, *, error_stream: bool = False, **fields) -> None:
        if printing["silent"]:
            return
        with _OUTPUT_LOCK:
            try:
                if args.json_events:
                    print(json.dumps({"event": event, "message": message, **fields}, ensure_ascii=False), flush=True)
                else:
                    _say(message, sys.stderr if error_stream else sys.stdout, passing=event == "progress")
            except BrokenPipeError:
                raise
            except OSError:
                # Once the book is saved, a full disk under the redirected messages does not undo the run.
                if not printing["saved"]:
                    raise
                printing["silent"] = True
                _silence_streams()

    if args.command == "doctor":
        if args.provider != "all":
            report("authentication_ok", _check_sign_in(args.provider), provider=args.provider)
            return
        ready = 0
        for provider in DEFAULT_MODELS:
            try:
                message = _check_sign_in(provider)
            except (ProviderError, ValueError) as exc:
                report("provider_status", f"Не готов · {provider}. {exc}", provider=provider, ready=False)
            else:
                ready += 1
                report("provider_status", f"Готов · {provider}. {message}", provider=provider, ready=True)
        if not ready:
            raise ProviderError("Ни один провайдер пока не готов. Выполните один из советов выше.")
        return

    def report_gaps(book: Book) -> None:
        places, missing = chapter_breaks_in_numbers(book)
        if places:
            shown = ", ".join(f"после {before} сразу {after}" for before, after in places[:SITE_LINES_SHOWN])
            more = f" и ещё {len(places) - SITE_LINES_SHOWN}" if len(places) > SITE_LINES_SHOWN else ""
            report("chapter_gaps", ("Похоже, в книге не хватает глав: " if missing else "Главы стоят не по порядку: ")
                   + f"{shown}{more}. Проверьте файл до перевода.", error_stream=True, places=len(places), missing=missing)

    if args.command == "check":
        _check_translation(args, report)
        return

    if args.command == "unite":
        _unite_books(args, report)
        return

    if args.command == "join":
        args.folder = named_by(args.folder)
        several = args.folder if len(args.folder) > 1 else []
        args.folder = args.folder[0]
        for path in several or [args.folder]:
            if not path.exists():
                raise UsageError(missing_book(path))
            if several and not (path.is_file() and path.suffix.lower() in {".txt", *PAGE_SUFFIXES}):
                raise UsageError(f"Несколькими путями перечисляют файлы с главами TXT, HTML или DOCX, а это не такой файл: {path}. Папку или архив укажите по одному.")
        if several:
            if args.output is None:
                raise UsageError("Для нескольких файлов укажите, куда сохранить книгу: -o книга.txt")
            several = list(dict.fromkeys(path.resolve() for path in several))
            if len({path.anchor for path in several}) > 1:
                raise UsageError("Файлы лежат на разных дисках. Положите их в одну папку.")
            args.folder = Path(os.path.commonpath([path.parent for path in several]))
        archive = is_archive(args.folder)
        single = args.folder.suffix.lower() in PAGE_SUFFIXES and args.folder.is_file()
        if not archive and not single and not args.folder.is_dir():
            raise UsageError(f"Команда join ждёт папку с файлами TXT, архив ZIP, документ Word, PDF или книгу Kindle: {args.folder}")
        folder = args.folder.resolve()
        output = args.output or joined_name(folder)
        if output.suffix.lower() != ".txt" or output.is_dir():
            raise UsageError("Итоговый файл должен иметь расширение .txt.")
        if not archive and not single and not several and output.resolve().is_relative_to(folder):
            raise UsageError("Итоговый файл положите вне папки с главами, иначе следующая сборка примет его за главу.")
        validate_job_paths(several, None, [output], args.force)
        joined = join_folder(folder, args.encoding, several) if several else join_archive(folder, args.encoding) if archive else join_folder(folder.parent, args.encoding, [folder]) if single \
            else join_folder(folder, args.encoding)
        if single:
            folder = folder.parent
        write_outputs([(output, joined.write)], args.force)
        names = [str(path.relative_to(folder)) for path in joined.files]
        skipped = f" Без китайского текста, пропущено: {len(joined.skipped)}." if joined.skipped else ""
        skipped += f" Повторяют другой файл, пропущено: {len(joined.copies)}." if joined.copies else ""
        separate = whole_books(joined.files, args.encoding) if not archive else False
        if separate:
            skipped += " Файлы похожи на отдельные книги: в каждом свои главы с первой. Тогда переводите их по одной."
        report("joined", (f"Собрано файлов: {len(names)}, от «{names[0]}» до «{names[-1]}»." if len(names) > 1 else f"Текст взят из файла «{names[0]}».") + skipped, error_stream=True,
               files=names, skipped=[str(path.relative_to(folder)) for path in joined.skipped],
               copies=[str(path.relative_to(folder)) for path in joined.copies], separate_books=separate)
        report_gaps(read_book(output))
        report("output", str(output), path=str(output.resolve()), role="book")
        return

    document = args.input if args.input.is_dir() and book_suffix(args.input) not in BOOK_FORMATS or is_archive(args.input) or args.input.suffix.lower() in PAGE_SUFFIXES and args.input.is_file() else None
    if document is not None:
        args.input = _text_of(args.input, report, getattr(args, "encoding", None))
        # The chapters may be in any encoding, the book made of them is in UTF-8.
        args.encoding = None
    if args.input.suffix.lower() != ".txt":
        if getattr(args, "txt_map", None) is not None:
            raise UsageError("--txt-map применяется только к TXT.")
        if getattr(args, "encoding", None):
            raise UsageError("--encoding применяется только к TXT.")
    sample_pairs = getattr(args, "sample_pairs", False)
    sample_versions = getattr(args, "sample_versions", False)
    if sample_pairs and not args.json_events:
        raise UsageError("--sample-pairs применяется вместе с --json-events.")
    if sample_versions and (not sample_pairs or not args.edit):
        raise UsageError("--sample-versions применяется вместе с --sample-pairs и --edit.")
    operation = args.operation if args.command == "inspect" else args.command
    preview = operation == "sample"
    list_chapters = getattr(args, "list_chapters", False)
    batch_range = getattr(args, "start_batch", None) is not None or getattr(args, "batches", None) is not None
    if batch_range and (not preview or list_chapters):
        raise UsageError("--start-batch и --batches применяются к sample и inspect --for sample без --list-chapters.")
    references = getattr(args, "chapter", None) or []
    chapter_file = getattr(args, "chapter_file", None)
    spread = getattr(args, "spread", False)
    if spread and (not preview or list_chapters):
        raise UsageError("--spread применяется к sample и inspect --for sample без --list-chapters.")
    if spread and (references or chapter_file is not None or args.start_batch is not None):
        raise UsageError("--spread сам выбирает места книги: уберите --start-batch, --chapter и --chapter-file.")
    mend_of = getattr(args, "mend_of", None) or frozenset()
    if unmendable := sorted(mend_of - set(MENDABLE)):
        raise UsageError(f"--mend-of не исправляет {', '.join(unmendable)}. Допустимы: {', '.join(MENDABLE)}.")
    mending = getattr(args, "mend", False) or bool(mend_of)
    proofreading_enabled = getattr(args, "proofreading", False) or mending
    save_doubts = getattr(args, "save_doubts", None)
    if save_doubts is not None and not proofreading_enabled:
        raise UsageError("--save-doubts применяется вместе с --proofreading.")
    if (doubts_of := getattr(args, "doubts_of", None)) is not None and save_doubts is None:
        raise UsageError("--doubts-of выбирает места для списка: задайте и --save-doubts.")
    if save_doubts is not None and save_doubts.suffix.lower() not in (".txt", ".html"):
        raise UsageError("--save-doubts ждёт путь к файлу с расширением .txt или .html.")
    save_pairs = getattr(args, "save_pairs", None)
    if save_pairs is not None and save_pairs.suffix.lower() not in TABLES:
        raise UsageError("--save-pairs ждёт путь к файлу с расширением .xlsx, .csv или .tmx.")
    boundaries_only = getattr(args, "sample_boundaries", False)
    if boundaries_only and (not preview or list_chapters):
        raise UsageError("--sample-boundaries применяется к inspect --for sample без --list-chapters.")
    save_fixes = getattr(args, "save_fixes", None)
    if save_fixes is not None and (list_chapters or boundaries_only):
        raise UsageError("--save-fixes нельзя сочетать с --list-chapters и --sample-boundaries.")
    if save_fixes is not None and save_fixes.suffix.lower() != ".txt":
        raise UsageError("--save-fixes ждёт путь к файлу с расширением .txt.")
    expected_revision = getattr(args, "chapter_revision", None)
    chapter_flag = "--chapter-file" if chapter_file is not None else "--chapter"
    if references or chapter_file is not None:
        if list_chapters:
            raise UsageError(f"--list-chapters нельзя сочетать с {chapter_flag}.")
        if not preview:
            raise UsageError(f"{chapter_flag} применяется к sample и inspect --for sample.")
        if batch_range:
            raise UsageError(f"{chapter_flag} нельзя сочетать с --start-batch или --batches.")
    if expected_revision is not None and not references:
        raise UsageError("--chapter-revision применяется вместе с --chapter.")
    if chapter_file is not None:
        selected_numbers, expected_revision = _read_chapter_file(chapter_file)
    else:
        selected_numbers = [number for number, _ in references]
    numbers = tuple(sorted(set(selected_numbers)))
    chapter_number = numbers[0] if len(numbers) == 1 else numbers or None
    revisions = {revision for _, revision in references if revision is not None}
    if expected_revision is not None and revisions:
        raise UsageError("Укажите ревизию главы один раз.")
    # Checked before the chapter list too, which returns early: an invalid combination fails everywhere.
    review_edits = getattr(args, "review_edits", False)
    repair_review = getattr(args, "repair_review", False)
    if (review_edits or repair_review) and (operation == "glossary" or not args.edit):
        flag = "--repair-review" if repair_review else "--review-edits"
        raise UsageError(f"{flag} применяется к переводу или пробе вместе с --edit.")
    if getattr(args, "retry_kept_drafts", False) and not args.edit:
        raise UsageError("--retry-kept-drafts применяется вместе с --edit.")
    fix, unfix = getattr(args, "fix", None), getattr(args, "unfix", None)
    remark = getattr(args, "remark", None)
    if remark is not None and fix is None:
        raise UsageError("--remark применяется вместе с --fix.")
    fix_text = getattr(args, "fix_text", None)
    if fix_text is not None and (fix is None or remark is not None):
        raise UsageError("--fix-text применяется вместе с --fix и без --remark.")
    partial = getattr(args, "partial", False)
    for option, value in (("--fix", fix), ("--unfix", unfix)):
        if value is not None and not any(map(str.isalnum, value)):
            raise UsageError(f"{option} ждёт фразу из абзаца.")
    fix_file = getattr(args, "fix_file", None)
    if partial and (fix, unfix, fix_file) != (None, None, None):
        raise UsageError("--partial нельзя сочетать с --fix, --fix-file и --unfix.")
    try:
        renaming = [parse_rename(text) for text in getattr(args, "rename", None) or []]
    except ValueError as exc:
        raise UsageError(f"--rename: {exc}") from None
    if renaming and (partial or (fix, unfix, fix_file) != (None, None, None)):
        raise UsageError("--rename нельзя сочетать с --partial, --fix, --fix-file и --unfix.")
    # The table of --save-pairs, edited by the reader, says which paragraphs changed only beside the book itself.
    fix_table = read_pairs(fix_file) if fix_file is not None and fix_file.suffix.lower() in TABLES else None
    wishes = ([] if fix_table is not None else read_wishes(fix_file) if fix_file is not None else [Wish(fix, remark or "", fix_text)] if fix is not None
              else [Wish(unfix, undo=True)] if unfix is not None else [])
    ready_path: Path | None = getattr(args, "ready", None)
    if ready_path is not None and (operation != "translate" or list_chapters):
        raise UsageError("--ready применяется к переводу всей книги или её глав, а не к пробе, глоссарию и --list-chapters.")
    if getattr(args, "edit_ready", False) and (ready_path is None or not args.edit):
        raise UsageError("--edit-ready применяется вместе с --ready и --edit.")
    until = getattr(args, "until_chapter", None)
    if until is not None and (preview or list_chapters):
        raise UsageError("--until-chapter нельзя сочетать с пробой и --list-chapters.")
    from_chapter = getattr(args, "from_chapter", None) or 1
    if from_chapter > 1 and (preview or list_chapters):
        raise UsageError("--from-chapter нельзя сочетать с пробой и --list-chapters.")
    if until is not None and from_chapter > until:
        raise UsageError(f"--from-chapter {from_chapter} больше, чем --until-chapter {until}.")
    part = until is not None or from_chapter > 1
    with_chapters = list_chapters or bool(numbers) or part
    needs_revision = list_chapters or bool(numbers) or proofreading_enabled or args.txt_map is not None
    revision = chapter_revision(args.input, args.encoding, args.txt_map) if needs_revision else None
    if (expected_revision is not None and expected_revision != revision
            or revisions and revisions != {(revision or "")[:16]}):
        raise ValueError("Выбор главы устарел. Загрузите оглавление заново и выберите главу.")
    parallel = getattr(args, "parallel", None)
    if parallel is not None and not 1 <= parallel <= MAX_PARALLEL:
        raise UsageError(f"--parallel должен быть от 1 до {MAX_PARALLEL}.")
    if list_chapters:
        chapters = read_chapters(args.input, args.encoding, args.txt_map)
    else:
        settings = load_config(args.config, getattr(args, "provider", None))
        try:
            settings = overridden(settings, models=args.model, reasoning=args.reasoning, style=args.style, fandom=args.fandom)
        except ValueError as exc:
            raise UsageError(str(exc)) from None
        if parallel is not None:
            settings = replace(settings, parallel=parallel)
        if getattr(args, "character_notes", False):
            settings = replace(settings, character_notes=True)
        if getattr(args, "skip_site_lines", False):
            settings = replace(settings, skip_site_lines=True)
        # Parallel lanes follow chapter boundaries, so the catalog is needed even for a whole-book run.
        book = read_book(args.input, args.encoding, with_chapters=with_chapters or settings.parallel > 1 or proofreading_enabled or save_pairs is not None,
                         txt_map=args.txt_map, skip_site_lines=settings.skip_site_lines)
    if revision is not None and revision != chapter_revision(args.input, args.encoding, args.txt_map):
        raise ValueError("Книга или карта TXT изменилась при чтении. Повторите выбор главы.")
    lost = [] if list_chapters else [
        snippet(text, match.start(), match.end(), 12) for section in book.sections for unit in section
        if _NO_CHARACTER.search(unit.source) and (text := unit.visible_text(unit.source)) for match in _NO_CHARACTER.finditer(text)]
    if not list_chapters and book.absent:
        shown = ", ".join(book.absent[:SITE_LINES_SHOWN]) + (f" и ещё {len(book.absent) - SITE_LINES_SHOWN}" if len(book.absent) > SITE_LINES_SHOWN else "")
        report("absent", f"В книге нет файлов, которые названы в её порядке чтения: {shown}. Переведётся остальное; если это главы, скачайте книгу заново.",
               error_stream=True, files=list(book.absent))
    if len(lost) >= LOST_ENOUGH or any("\ufffd" in text for text in lost):
        report("lost_characters", f"Не читается знаков в тексте: {len(lost)}. Файл повреждён, или сайт заменил часть иероглифов "
               f"своими значками. Например: «{lost[0]}». Модель угадает их по смыслу и может ошибиться, поэтому поищите другой файл книги.",
               error_stream=True, places=len(lost), examples=list(dict.fromkeys(lost))[:SITE_LINES_SHOWN])
    language = None if list_chapters else other_original(unit.source for section in book.sections for unit in section)
    if language is not None:
        report("language", f"Похоже, книга на {language} языке. Переводчик рассчитан на китайский: перевод с другого языка будет ненадёжным.",
               error_stream=True, language=language)
    if not list_chapters and getattr(args, "ready", None) is None and translated_beside(args.input):
        report("bilingual_book", "В книге рядом с китайским текстом уже стоит русский. Проверить этот перевод без модели: "
               f'check "{args.input}", сохранить его без китайского: unite "{args.input}" -o "{args.input.stem}.ru.epub" --without-original.', error_stream=True)
    if list_chapters:
        assert revision is not None, "Список глав всегда читается с ревизией."
        catalog = [{"number": number, "reference": f"{number}@{revision[:16]}",
                    "title": chapter.title, "units": chapter.unit_count}
                   for number, chapter in enumerate(chapters, 1)]
        message = ("\n".join(f"{entry['reference']} · {entry['title']} · блоков: {entry['units']}" for entry in catalog)
                   or "Главы по заголовкам не найдены. Можно выбрать пробу по пакетам.")
        report("chapters", message, chapters=catalog, revision=revision)
        return
    chapter = None
    if numbers:
        if numbers[0] < 1 or numbers[-1] > len(book.chapters):
            raise ValueError(f"{chapter_flag} вне диапазона. Глав с китайским текстом: {len(book.chapters)}.")
        chapter = chapter_selection(book.chapters[number - 1] for number in numbers)
    to_chapter = until or 0
    if part:
        flag, to_chapter = ("--until-chapter", until) if until is not None else ("--from-chapter", len(book.chapters))
        if max(from_chapter, to_chapter) > len(book.chapters) or not book.chapters:
            raise ValueError(f"{flag} вне диапазона. Глав с китайским текстом: {len(book.chapters)}." if book.chapters else
                             f"{flag}: границы глав в книге не найдены. Для TXT их задаёт карта глав, --txt-map.")
        names = [" ".join(book.chapters[number - 1].title.split())[:80] for number in (from_chapter, to_chapter)]
        report("chapters_taken", f"Берутся первые главы, {to_chapter} из {len(book.chapters)}. Последняя: {names[1]}." if from_chapter == 1 else
               f"Берутся главы с {from_chapter} по {to_chapter} из {len(book.chapters)}. Первая: {names[0]}. Последняя: {names[1]}.",
               error_stream=True, chapters=to_chapter, total=len(book.chapters), last=book.chapters[to_chapter - 1].title, **({"first": from_chapter} if from_chapter > 1 else {}))
        beyond = book.beyond(to_chapter, from_chapter)
        if beyond:
            book.part = _part_name(names, from_chapter, to_chapter)
        if book.cut is not None:
            book.cut({place for place, unit in enumerate(book.sections[0]) if id(unit) in beyond})
    else:
        beyond = set()

    def taken(groups: list[Group]) -> tuple[list[Group], tuple[list[Group], list[int]] | None]:
        """The batches of the chapters that this run translates, with the book around them unless it takes the whole book."""
        return opening_chapters(book, groups, to_chapter, from_chapter) if part and beyond else (groups, None)

    glossary = load_glossary(args.glossary)
    series_names = None
    if args.series is not None:
        if args.series.suffix.lower() != ".json" or args.series.is_dir() or not args.series.absolute().parent.is_dir():
            raise UsageError(f"--series ждёт путь к файлу .json в существующей папке: {args.series}")
        in_file = load_series(args.series)
        args.cache_file = begun = state_for_reading(args.state or default_state_path(args.input))
        # A link beside the book is refused below, so it is not followed here either.
        series_names = None if args.state is None and begun.is_symlink() else begun_with(begun)
        later = [] if series_names is None else [term for term in in_file if term not in series_names]
        if series_names is None:
            series_names = in_file
        glossary = with_names(glossary, series_names.items())
        if series_names or later:
            newer = f" В файле есть и другие: {len(later)}. Эта книга начата без них, их возьмут следующие тома." if later else ""
            report("series", f"Имён серии взято: {len(series_names)}.{newer}", error_stream=True, names=len(series_names), later=len(later))
    ready_texts: dict[int, str] = {}
    if ready_path is not None:
        book_units = [unit for section in book.sections for unit in section]
        made = read_ready(ready_path, args.input, book_units, args.encoding, expand_glossary(glossary))
        ready_texts = {id(book_units[place]): text for place, text in made.texts.items() if id(book_units[place]) not in beyond}
        whole = len(book_units) - len(beyond)
        glossary = {**made.names, **glossary}
        report("ready", f"Готовых абзацев взято: {len(ready_texts)} из {whole}. "
               + ("Модель переведёт остальные." if len(ready_texts) < whole else "Переводить нечего.")
               + (f" Имён взято из готовой части: {len(made.names)}." if made.names else ""), error_stream=True,
               taken=len(ready_texts), paragraphs=whole, names=len(made.names))

    def lacking(chosen: list[Group]) -> list[Group]:
        """The batches that need the model for a paragraph at least."""
        return [group for group in chosen if any(id(piece.unit) not in ready_texts or not (piece.first and piece.last) for piece in group)] if ready_texts else chosen

    spellings = expand_glossary(glossary)
    groups = list(batches(book, settings.batch_chars, tuple(spellings), chapter=chapter,
                          separate_gaps=len(numbers) > 1, addresses=proofreading_enabled,
                          split_chapters=settings.parallel > 1))
    groups, around = taken(groups)
    state: Path | None = None if boundaries_only else args.state or default_state_path(args.input)
    if not boundaries_only and args.state is not None and not args.state.parent.is_dir():
        raise UsageError(f"Папка для файла кеша не существует: {args.state.parent}")
    if state is not None and args.state is None and state.is_symlink():
        # A hidden cache beside a downloaded book is not chosen by the user; a link could send answers anywhere.
        raise ValueError(f"Кеш рядом с книгой оказался символической ссылкой: {state}. "
                         "Удалите её или укажите кеш явно параметром --state.")
    if args.command == "inspect" and state is not None:
        state = state_for_reading(state)
        if state.exists() and not state.is_file():
            raise ValueError(f"Для кеша нужен путь к файлу SQLite. {state}")
        if save_fixes is not None:
            args.cache_file = state
            entries, renamed = saved_fixes(state, book), saved_renames(state)
            if not entries:
                renamed_text = "; ".join(f"«{old}» → «{new}»" for old, new in renamed.items())
                report("notice", "В кеше этой книги нет исправленных абзацев. Файл не создан."
                       + (f" Заменены имена: {renamed_text}." if renamed_text else ""), error_stream=True, outputs=[])
                return
            if save_fixes.exists():
                raise ValueError(f"Файл уже существует: {save_fixes}. Укажите другое имя.")
            validate_job_paths([path for path in (args.input, args.txt_map) if path is not None], state, [save_fixes], False)
            write_outputs([(save_fixes, lambda path: write_wishes(path, entries, renamed))], False)
            report("fixes", f"Сохранено исправленных абзацев: {len(entries)}. Файл подходит для --fix-file.",
                   error_stream=True, paragraphs=len(entries))
            report("output", str(save_fixes), path=str(save_fixes.resolve()), role="fixes")
            return
    # Kept for the error message: a hidden cache beside the book is a file the user never chose.
    args.cache_file = state
    book_groups, places = groups, []
    if spread and groups:
        amount = min(args.batches or SPREAD_BATCHES, len(groups))
        places = [(2 * number + 1) * len(groups) // (2 * amount) for number in range(amount)]
        groups = [groups[place] for place in places]
    offset = args.start_batch - 1 if preview and args.start_batch is not None else 0
    limit = (len(groups) if chapter is not None or spread else
             args.batches if preview and args.batches is not None else 1)
    if preview and limit < 1 and not spread:
        raise UsageError("--batches должен быть положительным.")
    if preview and (offset < 0 or offset >= max(1, len(groups))):
        raise ValueError(f"--start-batch вне диапазона. Пакетов: {len(groups)}.")

    # The text that the book gets in each paragraph, for the list at its end and for --save-pairs.
    book_texts: dict[int, str] = {}

    def text_of(unit, fixes: Fixes | None) -> str | None:
        return fixes.text(unit) if fixes is not None and id(unit) in fixes.paragraphs else book_texts.get(id(unit))

    def process_book(requests: Requests, progress, groups_ready=None, proofreading=None, track=False, renames=None):
        work_groups, book_around = groups, around
        requests.ready, requests.edit_ready = ready_texts, getattr(args, "edit_ready", False)
        fixes = Fixes(requests.db, book, track=track, renames=renames)
        terms = glossary
        lookup = spellings

        def placed(unit, text: str) -> str:
            text = fixes.apply(unit, text)
            if getattr(args, "name_list", False) or save_pairs is not None:
                book_texts[id(unit)] = unit.visible_text(text)
            return text

        sample: list[SamplePair] | None = [] if preview else None
        if operation == "glossary" or not args.no_auto_glossary:
            glossary_groups = work_groups[offset:offset + limit] if preview else lacking(work_groups)
            respelled: dict[str, tuple[str, str]] = {}
            terms = extract(requests, glossary_groups, terms, progress, proofreading=proofreading,
                            workers=settings.parallel, together=not places, translating=operation != "glossary", book_groups=None if ready_texts else work_groups, first=offset if preview else 0,
                            skipped=None if requests.inspect_cache else lambda message: report(
                                "glossary_skipped", message, error_stream=True),
                            respelled=lambda term, was, now: respelled.setdefault(term, (was, now)))
            if respelled:
                listed = "; ".join(f"{term} «{was}» → «{now}»" for term, (was, now) in list(respelled.items())[:NAME_DOUBTS_SHOWN])
                more = f"; и ещё {len(respelled) - NAME_DOUBTS_SHOWN}" if len(respelled) > NAME_DOUBTS_SHOWN else ""
                report("names_respelled", f"Имена записаны так, как принято в русских книгах: {listed}{more}. Своё написание можно задать в --glossary.",
                       error_stream=True, names=[[term, was, now] for term, (was, now) in respelled.items()])
            if not requests.inspect_cache and (doubts := name_doubts(
                    {term: entry if isinstance(entry, str) else entry["ru"] for term, entry in terms.items()}, spellings)):
                shown = "; ".join(map(str, doubts[:NAME_DOUBTS_SHOWN]))
                more = f"; и ещё {len(doubts) - NAME_DOUBTS_SHOWN}" if len(doubts) > NAME_DOUBTS_SHOWN else ""
                slip = next((doubt for doubt in doubts if doubt.misspelled), None) if operation == "translate" else None
                rename = f" В готовой книге имя без новых запросов меняет --rename \"{slip.first[1]}={slip.second[1]}\"." if slip is not None else ""
                report("glossary_doubts", f"Проверьте имена, которые собрала модель: {shown}{more}. Исправить их можно в файле "
                       f"--save-glossary и передать его через --glossary.{rename}", error_stream=True, doubts=len(doubts),
                       pairs=[[doubt.first, doubt.second] for doubt in doubts])
            if terms.keys() != glossary.keys():
                lookup = expand_glossary(terms)
                if operation == "translate":
                    work_groups, book_around = taken(list(batches(
                        book, settings.batch_chars, tuple(lookup), addresses=proofreading_enabled, split_chapters=settings.parallel > 1)))
        if groups_ready is not None:
            groups_ready(len(work_groups))
        if operation != "glossary":
            # Nothing connects the places of --spread, so each opens with the Chinese text before it.
            breaks = (frozenset(range(len(places))) if places else
                      chapter_breaks(book, work_groups) if settings.parallel > 1 else frozenset())
            if settings.parallel > 1 and not requests.inspect_cache and work_groups and not places:
                selected = range(offset, offset + limit) if preview else range(len(work_groups))
                lanes = chapter_lane_count(book, work_groups, breaks, selected)
                # Text outside the chapters, such as the book title, runs in a lane of its own beside them.
                workers = min(settings.parallel, lane_count(work_groups, breaks, selected))
                message = (f"Глав для одновременного перевода: {lanes}, потоков: {workers}." if lanes > 1
                           else "Выбранные пакеты относятся к одной главе. Текст вне глав, например название "
                                f"книги, переводится одновременно с ней, потоков: {workers}." if workers > 1
                           else "Выбранные пакеты относятся к одной главе. Перевод идёт последовательно."
                           if breaks or len(book.chapters) > 1
                           else "В книге одна глава. Перевод идёт последовательно." if book.chapters
                           else "Границы глав не найдены. Перевод идёт последовательно.")
                report("parallel", message, error_stream=True, lanes=lanes, workers=workers)
            surroundings = (book_groups, places) if places else book_around
            if chapter is not None and settings.parallel > 1:
                # Chapters translate independently here, so with the text around it a sampled chapter sends the
                # requests of the whole book, and the translation takes the sample's answers from the cache.
                all_groups = list(batches(book, settings.batch_chars, tuple(spellings), split_chapters=True))
                if (positions := book_positions(all_groups, work_groups)) is not None:
                    surroundings = all_groups, positions
            translate(requests, work_groups, lookup, args.edit, progress, surroundings=surroundings,
                      notes=glossary_notes(terms), own_terms=spellings,
                      sample=sample, sample_versions=sample_versions, limit=limit if preview else None, start=offset,
                      review_edits=review_edits, repair_review=repair_review, proofreading=proofreading,
                      breaks=breaks, workers=1 if requests.inspect_cache else settings.parallel, fixed=placed, fix_of=fixes.of,
                      bilingual=getattr(args, "bilingual", False))
            if proofreading is not None:
                proofreading.finish(lookup)
        return terms, sample, fixes

    if args.command == "inspect":
        units = chapter.unit_count if chapter is not None else sum(map(len, book.sections)) - len(beyond)
        initial_count = len(groups[offset:offset + limit]) if preview else len(lacking(groups))
        chosen = groups[offset:offset + limit] if preview else lacking(groups)
        glossary_calls = 0 if operation != "glossary" and args.no_auto_glossary else len(chosen if places else glossary_batches(chosen, settings.batch_chars))
        group_label = "Пакетов до автоглоссария" if operation == "translate" and glossary_calls else "Пакетов"
        encoding_note = ""
        if book.encoding:
            # A wrong guess shows up at once as garbage in the opening lines, before any paid request.
            opening = " / ".join(unit.source[:40] for unit in book.sections[0][:2])
            encoding_note = f" Кодировка TXT: {book.encoding}." + (f" Начало: {opening}" if opening else "")
        # The amount of text says more about the cost than the number of requests does.
        characters = sum(len(HAN.findall(piece.text)) for group in (groups[offset:offset + limit] if preview else groups)
                         for piece in group)
        if not preview and (passages := repeated_passages(book)):
            amounts = sum(amount for _, amount in passages)
            opening = passages[0][0]
            report("repeated", f"Повторяется дословно: фрагментов {len(passages)}, иероглифов {amounts}. Первый повтор "
                   f"начинается «{opening}». " + (f"Лишних копий глав: {len(book.copies)}. Чтобы убрать их из книги, добавьте --skip-site-lines."
                                                 if book.copies else "Если это лишняя копия главы, удалите её, чтобы не переводить дважды."),
                   error_stream=True, passages=len(passages), characters=amounts,
                   openings=[text for text, _ in passages[:LEFT_SHOWN]])
        if not preview and book.copies and settings.skip_site_lines:
            report("copies", f"Убраны главы, которые повторяют другую слово в слово: {len(book.copies)}. Например: «{book.copies[0]}».",
                   error_stream=True, titles=list(book.copies))
        if not preview:
            report_gaps(book)
        if not preview and book.site_lines and not settings.skip_site_lines:
            examples = list(dict.fromkeys(book.site_lines))[:SITE_LINES_SHOWN]
            quoted = ", ".join(f"«{text[:40]}»" for text in examples)
            report("site_lines", f"Строк, похожих на вставки сайта: {len(book.site_lines)}. Например: {quoted}. Чтобы не "
                   "переводить их и убрать из книги, добавьте --skip-site-lines.", error_stream=True,
                   lines=len(book.site_lines), examples=examples)
        amount = f" Иероглифов{' в пробе' if preview else ''}: {characters:,}.".replace(",", " ")
        # A character becomes about three letters, and a printed page holds 1800 signs.
        pages = round(characters * 3.2 / 1800, -1 if characters < 560_000 else -2) if characters >= 5000 and not preview else 0
        amount += f" В переводе примерно {pages:,.0f} страниц.".replace(",", " ") if pages else ""
        report("inspection", f"Абзацев с китайским текстом: {units}.{amount} {group_label}: {len(book_groups)}.{encoding_note}",
               units=units, characters=characters, pages=int(pages), batches=len(book_groups), operation=operation, selected_batches=initial_count,
               chapters=list(numbers), encoding=book.encoding)
        if preview and initial_count:
            start, stop = offset + 1, offset + initial_count
            first, last = groups[offset][0], groups[stop - 1][-1]
            opening = first.unit.visible_text(first.text).strip()[:100]
            ending = last.unit.visible_text(last.text).strip()[-100:]
            label = ""
            if len(numbers) == 1 and chapter is not None:
                label = f"Глава {chapter_number} · {chapter.title}\n"
            elif numbers:
                label = f"Выбрано глав: {len(numbers)}\n"
            if places:
                start, stop = places[0] + 1, places[-1] + 1
            shown = ", ".join(str(place + 1) for place in places) if places else f"{start}–{stop}"
            report("sample_range", f"{label}Пакеты {shown}\nПервый блок · {opening}\nПоследний блок · {ending}",
                   first_batch=start, last_batch=stop, opening=opening, closing=ending)
        if boundaries_only or state is None:
            return
        models = {stage: {"model": model.name, "reasoning": model.reasoning}
                  for stage, model in settings.models.items()}
        # The line is read by people, in the terminal and in the window's journal; the fields keep the keys.
        choices = ", ".join(f"{STAGE_NAMES.get(stage, stage)} · {model.name}, "
                            f"рассуждение {model.reasoning or 'по умолчанию'}"
                            for stage, model in settings.models.items())
        report("settings", f"{_PROVIDER_NAMES.get(settings.provider, settings.provider)}: {choices}",
               provider=settings.provider, models=models)
        cached_count = cached_hits = foreign_count = 0
        resolved_groups = None

        def remember_groups(amount):
            nonlocal resolved_groups
            resolved_groups = amount if not ready_texts else None

        request_budget = None
        billed: dict[str, Tokens] = {}
        survey: Counter[str] | None = None
        first_missing = ("glossary" if glossary_calls else "translate") if groups else None
        per_chapter = False
        if state.is_file():
            # The replay of a large book takes a while, and a read lock held that long would make a translation
            # writing to the same cache give up on an answer it has already received. A copy in memory is taken
            # under one short lock instead.
            with open_state_readonly(state) as source, closing(sqlite3.connect(":memory:")) as db:
                source.backup(db)
                source.close()
                cached_count, foreign_count = cached_answers(db)
                request_budget = read_request_budget(db)
                billed = billed_tokens(db)
                if cached_count:
                    probe = Requests(db, settings, inspect_cache=True,
                                     retry_kept_drafts=getattr(args, "retry_kept_drafts", False),
                                     fresh_context=getattr(args, "fresh_context", False),
                                     leave_failed=getattr(args, "leave_failed", False))
                    first_missing = None
                    try:
                        process_book(probe, lambda *_: None, remember_groups)
                    except CacheMiss as miss:
                        first_missing, per_chapter = miss.stage, miss.per_chapter
                    cached_hits = probe.hits
                    if first_missing is not None:
                        # After a changed term or another setting most answers may still fit: every batch is looked up.
                        counter = Requests(db, settings, inspect_cache=True,
                                           retry_kept_drafts=getattr(args, "retry_kept_drafts", False),
                                           fresh_context=getattr(args, "fresh_context", False),
                                           leave_failed=getattr(args, "leave_failed", False))
                        counter.survey = survey = Counter()
                        process_book(counter, lambda *_: None)
        translated = 0 if operation == "glossary" else initial_count
        if operation == "translate" and resolved_groups is not None:
            translated = resolved_groups
        edit_calls = (len(groups) if getattr(args, "edit_ready", False) else translated) if args.edit else 0
        review_calls = edit_calls if review_edits or repair_review else 0
        provisional = operation == "translate" and bool(glossary_calls) and resolved_groups is None
        review_detail = ""
        if repair_review:
            review_detail = f", сверка с исправлениями: {review_calls}"
        elif review_edits:
            review_detail = f", сверка: до {review_calls}"
        estimate = "Если начинать с нуля, запросов понадобится примерно" if provisional else "Если начинать с нуля, запросов понадобится"
        maximum = "до " if review_edits and not provisional else ""
        detail = " После глоссария число может измениться." if provisional else ""
        auto_glossary = operation == "glossary" or not args.no_auto_glossary
        stages = [f"глоссарий: {glossary_calls}"] if auto_glossary or glossary_calls else []
        if operation != "glossary":
            stages.append(f"перевод: {translated}")
        if args.edit and operation != "glossary":
            stages.append(f"редактура: {edit_calls}")
        report("plan", f"{estimate} {maximum}{glossary_calls + translated + edit_calls + review_calls} "
               f"({', '.join(stages)}{review_detail}).{detail}",
               glossary=glossary_calls, translate=translated, edit=edit_calls, review=review_calls,
               provisional=provisional, conditional_review=review_edits, repair_review=repair_review,
               auto_glossary=auto_glossary,
               edit_enabled=bool(edit_calls) or getattr(args, "edit", False) and operation != "glossary")
        foreign = (f" Ещё {foreign_count} сохранены не на этом компьютере или старой версией и будут запрошены заново."
                   if foreign_count else "")
        report("cache", f"Готовых ответов в кеше этой книги: {cached_count}.{foreign}", cached_answers=cached_count,
               untrusted_answers=foreign_count)
        if operation == "translate" and not part and not cached_count and len(groups) >= LONG_BOOK:
            amount = len(book.chapters) or len(read_chapters(args.input, args.encoding, args.txt_map))
            suggested = amount * FIRST_BATCHES // len(groups) // 10 * 10
            if 10 <= suggested <= amount // 2:
                report("long_book", f"Книга длинная: глав {amount}, пакетов {len(groups)}. Можно начать с первых глав, --until-chapter {suggested}, а остальное "
                       "перевести потом: готовые главы возьмутся из кеша.", error_stream=True, chapters=amount, first=suggested)
        if not groups:
            report("cache_replay", f"Китайский текст для обработки не найден. Запросов к модели не будет.{no_chinese(args)}",
                   reusable_answers=0, complete=True, first_missing_stage=None)
        elif first_missing is None:
            report("cache_replay", f"Всё уже переведено: новых запросов не будет, готовых ответов в кеше {cached_hits}.",
                   reusable_answers=cached_hits, complete=True, first_missing_stage=None)
        else:
            scope = " в каждой главе" if per_chapter else ""
            report("cache_replay", f"Готовых ответов{scope} до первого нового запроса: {cached_hits}. "
                   f"Дальше новые запросы: {STAGE_NAMES[first_missing]}.",
                   reusable_answers=cached_hits, complete=False, first_missing_stage=first_missing)
            fresh = {"glossary": glossary_calls, "translate": translated, "edit": edit_calls, "review": review_calls}
            if survey is not None:
                # A batch translated anew is edited and reviewed anew.
                fresh = {"glossary": survey["glossary"], "translate": survey["translate"]}
                fresh["edit"] = survey["edit"] + fresh["translate"] if edit_calls else 0
                fresh["review"] = survey["review"] + fresh["edit"] if review_calls else 0
                parts = ", ".join(f"{STAGE_NAMES[stage]}: {amount}" for stage, amount in fresh.items() if amount)
                report("new_requests", f"Новых запросов понадобится примерно {sum(fresh.values())} ({parts}). Остальное есть "
                       "в кеше.", requests=sum(fresh.values()), stages=fresh)
            asked: Counter[str] = Counter()
            for stage, amount in fresh.items():
                asked[settings.models[stage].name] += amount
            if settings.provider in PAID_PROVIDERS and (expected := expected_cost(asked, billed, settings.prices)):
                report("expected_cost", f"Новые запросы обойдутся примерно в {dollars(expected)}: столько же в среднем стоили прежние запросы для этой книги.",
                       cost_usd=round(expected, 4))
        if request_budget is not None:
            attempts, ceiling = request_budget
            report("request_budget", f"Запросов к модели за все запуски: {attempts}. Общий лимит: "
                   f"{ceiling if ceiling is not None else 'не задан'}.", attempts=attempts, ceiling=ceiling)
        return

    if args.max_calls is not None and args.max_calls < 0:
        raise UsageError("--max-calls должен быть неотрицательным.")
    if args.max_cost is not None:
        if not 0 < args.max_cost < math.inf:
            raise UsageError("--max-cost должен быть числом больше нуля.")
        if settings.provider not in PAID_PROVIDERS:
            raise UsageError("--max-cost работает с openai-api и anthropic-api: остальные провайдеры не берут плату за каждый запрос.")
        if unknown := sorted({model.name for model in settings.models.values() if price_of(model.name, settings.prices) is None}):
            raise UsageError(f"Цена модели {', '.join(unknown)} неизвестна. Укажите её в профиле: таблица [prices] в docs/providers.md.")
    if args.max_total_calls is not None and not -1 <= args.max_total_calls <= 2**63 - 1:
        raise UsageError("--max-total-calls должен быть неотрицательным целым числом или -1.")
    if args.tighten_total_calls is not None and not 0 <= args.tighten_total_calls <= 2**63 - 1:
        raise UsageError("--tighten-total-calls должен быть неотрицательным целым числом.")
    collect = args.command == "glossary"
    fixing = bool(wishes or renaming or fix_table is not None)
    # From here on, so that the text of every paragraph is remembered.
    footnotes = Footnotes(unit for section in book.sections for unit in section) if getattr(args, "footnotes", False) else None
    if (partial or fixing) and (proofreading_enabled and not partial or mending or save_doubts is not None or args.save_glossary is not None or args.max_total_calls is not None
                                or args.tighten_total_calls is not None):
        raise UsageError(f"{'--partial' if partial else '--unfix' if unfix is not None else '--fix' if wishes or fix_table is not None else '--rename'} берёт готовый перевод из "
                         f"кеша: уберите {'' if partial else '--proofreading, '}--mend, --save-doubts, --save-glossary и общий лимит запросов.")
    default = default_output(args.input, "partial" if partial else args.command, chapter=chapter_number,
                             bilingual=getattr(args, "bilingual", False), until=until, first=from_chapter)
    for option, given in (("--output", args.output), ("--save-glossary", getattr(args, "save_glossary", None))):
        # A folder is not a file name, so the format check below would only confuse.
        if given is not None and given.is_dir():
            name = default.name if option == "--output" else default_output(args.input, "glossary").name
            raise UsageError(f"{option} ждёт путь к файлу, а {given} — папка. Например: {given / name}.")
    output = args.output or default
    glossary_output = output if collect else getattr(args, "save_glossary", None)
    if preview and output.suffix.lower() != ".txt":
        raise UsageError("Выходной файл пробы должен иметь формат TXT.")
    formats = output_suffixes(args.input)
    if not collect and not preview and book_suffix(output) not in formats:
        raise UsageError(f"Выходной файл должен иметь тот же формат, что и исходный: {formats[0]}." if len(formats) == 1
                         else f"Перевод сохраняется в одном из форматов: {', '.join(formats)}.")
    if book_suffix(output) == ".pdf" and not collect and not can_print():
        raise UsageError(NEEDS_QT)
    cover = getattr(args, "cover", None)
    for option in ("cover", "title", "author"):
        same = book_suffix(output) == book_suffix(args.input)
        if getattr(args, option, None) is not None and (same or book_suffix(output) in (".txt", ".zip")):
            own = {"cover": "обложка уже своя", "title": "название уже своё", "author": "автор уже свой"}[option]
            raise UsageError(f"--{option} нужен книге EPUB, FB2, DOCX или HTML, собранной из TXT: задайте её в --output, например -o книга.epub."
                             if formats[0] == ".txt" or not same else f"--{option} нужен только книге другого формата: у EPUB и FB2 {own}.")
    many = document is not None and (document.is_dir() or is_archive(document))
    beside_cover, drawn_inside = pictures_of(document) if document is not None and many else (None, [])
    if cover is not None:
        book.cover = read_cover(cover)
    elif document is not None and book_suffix(output) not in (".txt", ".zip"):
        book.cover = beside_cover if many else book_cover(document)
    if cover is None and book.cover is None and formats[0] == ".txt" and book_suffix(output) not in (".txt", ".zip") and (picture := cover_beside(document or args.input)) is not None:
        book.cover = picture[1]
        report("notice", f"Обложкой станет картинка рядом с книгой: {picture[0].name}. Другую задаёт --cover.", error_stream=True, outputs=[])
    if document is not None and book.illustrate is not None and book_suffix(output) not in (".txt", ".zip"):
        book.illustrate(drawn_inside if many else own_pictures(document, book.cover))
    elif document is not None and args.command == "translate" and not partial and not fixing and (
            drawn := len(drawn_inside if many else own_pictures(document))):
        report("notice", f"Картинок в «{document.name}»: {drawn}. В TXT им нет места, а в книгу другого формата они войдут, например с -o {document.stem}.epub.", error_stream=True, outputs=[])
    book.named, book.written_by = (" ".join(INVALID_TEXT.sub(" ", getattr(args, option, None) or "").split()) for option in ("title", "author"))
    beside_paths: list[Path] = getattr(args, "beside", [])
    beside = [Earlier(path, lambda: [unit.visible_text(unit.source).strip() for _, _, unit, _ in book_paragraphs(book)]) for path in beside_paths]
    if glossary_output is not None and glossary_output.suffix.lower() not in GLOSSARY_FILES:
        raise UsageError("Выходной глоссарий должен иметь расширение .json, .xlsx или .csv.")

    reads = [path for path in (args.input, args.config, args.glossary, args.series, args.txt_map, chapter_file, fix_file, cover, ready_path, document, *beside_paths) if path is not None]
    outputs = [output]
    if not collect and glossary_output is not None:
        outputs.append(glossary_output)
    if save_doubts is not None:
        outputs.append(save_doubts)
    if save_pairs is not None:
        outputs.append(save_pairs)
    validate_job_paths(reads, state, outputs, True)
    replacements = {output_path(path) for path in args.replace_existing}
    if replacements - {output_path(path) for path in outputs}:
        raise UsageError("--replace-existing должен указывать один из выходных файлов.")
    # With no --replace-existing the hint for an existing file names --force alone.
    overwrite = True if args.force else replacements or False
    recover_outputs(outputs)
    validate_job_paths(reads, state, outputs, overwrite)
    check_publication(outputs, overwrite)

    pace, pace_lock = Pace(), threading.Lock()

    def progress(stage: str, current: int, total: int) -> None:
        now = monotonic()
        with pace_lock:
            pace.step(stage, current, total, now)
            remaining = pace.remaining(stage, total, now)
        # A window or an MCP client words the estimate itself.
        left = f" · осталось {rough_time(remaining)}" if remaining is not None and not args.json_events else ""
        report("progress", f"{stage} {current}/{total}{left}", error_stream=True, stage=stage, current=current, total=total,
               **({} if remaining is None else {"remaining_seconds": round(remaining)}))

    assert state is not None, "Без кеша работает только проверка границ."
    def retry(stage: str, attempt: int, delay: float, error: ProviderError) -> None:
        report("retry", f"{error} Повтор этапа «{STAGE_NAMES.get(stage, stage)}» через {_pause_text(delay)} "
               f"(попытка {attempt}).",
               error_stream=True, stage=stage, attempt=attempt, delay=delay)

    def wait(stage: str, end: float, error: ProviderError) -> None:
        until = datetime.fromtimestamp(end)
        with pace_lock:
            pace.wait(end - time(), monotonic())
        report("limit_wait", f"{error} Жду до {until:%d.%m %H:%M} и продолжу. Готовые ответы сохранены в кеше.",
               error_stream=True, stage=stage, until=until.astimezone().isoformat(timespec="seconds"))

    def fix_paragraph(state_path: Path, fixes: Fixes, terms, wish: Wish) -> None:
        """Ask for the paragraph again, or return it to the model's own translation, and remember the outcome."""
        unit, replaced = (wish.unit, False) if wish.unit is not None else fixes.find(wish.phrase)
        before = fixes.text(unit)
        if wish.undo:
            if fixes.own(unit) == fixes.paragraphs[id(unit)].text:
                raise ValueError("Этот абзац не исправлялся, возвращать нечего.")
        elif replaced:
            # The same command again, after the paragraph was fixed but the book could not be written.
            report("fix", f"Этот абзац уже исправлен: «{before}» Чтобы изменить его снова, укажите фразу из нового текста.",
                   error_stream=True, original=unit.visible_text(unit.source), before=before, after=before)
            return
        elif wish.text is None and fix_file is not None and fixes.done(unit, wish.remark):
            report("fix", f"Этот абзац уже исправлен по этому замечанию: «{before}» Чтобы изменить его снова, измените замечание.",
                   error_stream=True, original=unit.visible_text(unit.source), before=before, after=before)
            return
        text = fixes.written(unit, wish.text) if wish.text is not None else None
        with open_state(state_path) as db:
            if text is None and not wish.undo:
                progress("Исправление", wishes.index(wish) + 1, len(wishes))
                # The limit of the run counts the requests for all its paragraphs.
                left = None if args.max_calls is None else max(0, args.max_calls - fix_requests["calls"])
                requests = Requests(db, settings, left, max_cost=args.max_cost, spent_before=fix_cost["dollars"], on_retry=retry, on_limit=wait if args.wait_for_limit else None)
                try:
                    text = fixes.ask(requests, "edit" if args.edit else "translate", unit, wish.remark,
                                     expand_glossary(terms), glossary_notes(terms), spellings)
                finally:
                    fix_requests["calls"] += requests.calls
                    fix_cost["dollars"] += requests.spent() or 0
                    if settings.provider in PAID_PROVIDERS:
                        requests.remember_tokens()
            fixes.save(db, unit, text)
            if wish.undo:
                fixes.remember(db, unit, UNFIXED)
            if fix_file is not None and wish.text is None:
                fixes.remember(db, unit, wish.remark)
        after = fixes.text(unit)
        note = " Модель оставила абзац без изменений: уточните замечание." if after == before and wish.text is None else ""
        report("fix", f"Было: {before}\nСтало: {after}{note}", error_stream=True,
               original=unit.visible_text(unit.source), before=before, after=after)

    def table_writer(fixes: Fixes | None) -> Callable[[Path], None]:
        assert save_pairs is not None
        kind = save_pairs.suffix.lower()
        return lambda path: write_pairs(path, book_pairs(book, lambda unit: text_of(unit, fixes)), kind)

    def add_name_list(terms, fixes: Fixes | None) -> None:
        renames = fixes.renames if fixes is not None else Renames()
        written = [(unit.visible_text(unit.source), text) for section in book.sections for unit in section if (text := text_of(unit, fixes))]
        lines = [renames.apply(line, count=False) for line in name_lines(terms, (unit.source for section in book.sections for unit in section if id(unit) not in beyond), written) if not INVALID_TEXT.search(line)]
        if lines and book.append is not None:
            book.append(NAME_LIST_TITLE, lines)
        else:
            report("notice", "В книге не нашлось имён из глоссария и слов, которые стоит пояснить: глава «Имена и термины» не добавлена.", error_stream=True)

    def add_footnotes(terms: Glossary | None, fixes: Fixes | None) -> None:
        if footnotes is None or book.annotate is None:
            return
        renames = fixes.renames if fixes is not None else Renames()
        own = [term_of_user(renames.apply(entry["ru"], count=False), (term, *entry.get("aliases", [])), entry["footnote"])
               for term, entry in (terms or {}).items() if isinstance(entry, dict) and "footnote" in entry]
        if notes := footnotes.place(own):
            book.annotate(notes)
        report("footnotes", f"Сносок добавлено: {len(notes)}." if notes else "Слов, которые стоит пояснить сноской, в книге не нашлось.",
               error_stream=True, notes=list(notes.values()))

    fix_requests = {"calls": 0}
    fix_cost = {"dollars": 0.0}

    def fix_paragraphs(state_path: Path, fixes: Fixes, terms) -> None:
        failed = 0
        if fix_table is not None:
            changed, strange = fixes.table_wishes(fix_table)
            wishes.extend(changed)
            if strange:
                shown = "; ".join(f"«{original[:40]}»" for original in strange[:NAME_DOUBTS_SHOWN])
                more = f" и ещё {len(strange) - NAME_DOUBTS_SHOWN}" if len(strange) > NAME_DOUBTS_SHOWN else ""
                report("notice", f"Строки таблицы не нашлись в книге и пропущены: {shown}{more}. Столбец «Оригинал» менять не нужно.",
                       error_stream=True)
            if not wishes:
                raise ValueError("В таблице нет изменённых абзацев: перевод в ней тот же, что в книге.")
        try:
            for wish in wishes:
                try:
                    fix_paragraph(state_path, fixes, terms, wish)
                except (ValueError, RejectedAnswer, ProviderRefusal) as exc:
                    # One wrong phrase in a list does not hold up the others; a spent limit does.
                    if len(wishes) == 1 or isinstance(exc, ProviderError) and not isinstance(exc, (RejectedAnswer, ProviderRefusal)):
                        raise
                    failed += 1
                    report("fix_failed", f"Не исправлено «{wish.phrase[:60]}»: {exc}", error_stream=True, phrase=wish.phrase)
        finally:
            calls = fix_requests["calls"]
            paid = f" Примерно {dollars(fix_cost['dollars'])}." if fix_cost["dollars"] else ""
            report("requests", f"Запросов к модели: {calls}. Ответов из кеша: 0.{paid}", error_stream=True, calls=calls, cache_hits=0)
        if failed == len(wishes):
            raise ValueError("Ни один абзац из списка не исправлен, книга осталась прежней.")
        if len(wishes) > 1:
            report("fixes", f"Исправлено абзацев: {len(wishes) - failed} из {len(wishes)}.", error_stream=True,
                   paragraphs=len(wishes) - failed)

    def mend_slips(requests: Requests, fixes: Fixes, proofreading: Proofreading, terms) -> None:
        result = mend(requests, fixes, proofreading, "edit" if args.edit else "translate", expand_glossary(terms), glossary_notes(terms),
                      spellings, progress, lambda before, after: report("mended", f"Было: {before}\nСтало: {after}", error_stream=True,
                                                                        before=before, after=after))
        if result.found:
            stopped = f" Остальные ждут следующего запуска: {result.stopped}" if result.stopped is not None else ""
            report("mending", f"{'Мест для исправления' if mend_of else 'Явных ошибок'}: {result.found}, исправлено сразу: {result.mended}.{stopped}", error_stream=True,
                   found=result.found, mended=result.mended)

    def proofread(spool: IO[str], respelled: Renames) -> Proofreading:
        def keep(row: dict) -> None:
            # The checks read the names as the glossary has them; the reader sees those of the book. The remark is for the model.
            shown = {key: respelled.apply(row[key], count=False) for key in ("reason", "translation_excerpt") if key in row}
            if "reason" in shown:
                shown["reason"] = explained(shown["reason"])
            spool.write(json.dumps({**row, **shown}, ensure_ascii=False) + "\n")

        proofreading = Proofreading(keep)
        proofreading.respell = lambda text: respelled.apply(text, count=False)
        proofreading.mended_kinds = mend_of
        return proofreading

    def report_proofreading(proofreading: Proofreading, spool: IO[str]) -> None:
        kinds = proofreading.kinds()
        listed = ", ".join(f"{Proofreading.ATTENTION[status]} {count}" for status, count in kinds.items())
        report("proofreading", f"Вычитка: замечаний {proofreading.findings}, стоит проверить {sum(kinds.values())}"
               f"{f' ({listed})' if listed else ''}"
               + (f", сверено частей {proofreading.checked} из {proofreading.parts}." if repair_review or review_edits or proofreading.checked else "."),
               revision=revision, source=str(args.input.resolve()), path=str(output.resolve()),
               parts=proofreading.parts, checked=proofreading.checked, findings=proofreading.findings,
               doubts=sum(kinds.values()), kinds=kinds,
               review_mode="repair" if repair_review else "changes" if review_edits else "off")
        if unsure := [f"{name} — {'женщина' if women[0] else 'мужчина'}" for name, women in proofreading.unsure_genders.items()
                      if len(women) >= UNSURE_GENDER]:
            more = f" и ещё {len(unsure) - NAME_DOUBTS_SHOWN}" if len(unsure) > NAME_DOUBTS_SHOWN else ""
            report("gender_advice", f"Род этих героев меняется в нескольких местах: {', '.join(unsure[:NAME_DOUBTS_SHOWN])}{more}. Напишите "
                   "пол в поле note глоссария, и модель будет его знать. Пакеты с этими именами тогда переведутся заново.",
                   error_stream=True, characters=len(unsure))
        pairs = []
        for written, usual in proofreading.renamable()[:NAME_DOUBTS_SHOWN]:
            # «Нэймэнгу» is one word, and «Внутренняя Монголия» two.
            with suppress(ValueError):
                pairs.append(parse_rename(f"{written}={usual}"))
        if pairs:
            options = " ".join(f'--rename "{written}={usual}"' for written, usual in pairs)
            report("rename_advice", f"Во всей готовой книге принятое написание без новых запросов ставит {options}.", error_stream=True,
                   pairs=[[["", written], ["", usual]] for written, usual in pairs])
        if worn := proofreading.phrases.worn()[:WORN_SHOWN]:
            report("worn_phrases", f"Обороты, которые книга повторяет слишком часто: {', '.join(f'«{phrase}» ({count})' for phrase, count in worn)}. "
                   "Если они мешают, замените часть из них или попросите в стиле их избегать, пока книга не начата.",
                   error_stream=True, phrases=[{"text": phrase, "count": count} for phrase, count in worn])
        chapter_of = _chapters_by_place(book)
        doubtful: Counter[int] = Counter()
        for row in filterfalse(proofreading.outdated, _book_order(spool)):
            address = f"{row['section']}/{row['block']}/{row['part']}"
            # The block numbers count only Chinese text, so the chapter is the quickest way to the place.
            if (number := chapter_of(row)) is not None:
                title = " ".join(book.chapters[number - 1].title.split())
                row.update(chapter=number, chapter_title=title)
                if (russian := translated_title(title, proofreading.titles)) != title:
                    row["chapter_translation"] = title = russian
                doubtful[number] += row["status"] in Proofreading.ATTENTION
                address += f" · {title[:60]}"
            reason = " ".join(row["reason"].split())
            quoted = f"{row['translation_excerpt']} · " if "translation_excerpt" in row else ""
            # The window takes the phrase for a fix from behind the last separator.
            original = row["original_excerpt"].replace(" · ", "·")
            stage = STAGE_NAMES.get(row["stage"], row["stage"])
            if args.json_events:
                message = f"{address} · {stage} · {reason} · {quoted}{original}"
            else:
                lines = (f"\n{address} · {stage}", reason, quoted.removesuffix(" · "), original)
                message = "\n    ".join(filter(None, lines))
            report("proofreading_item", message, revision=revision, **row)
        average = sum(doubtful.values()) / max(1, len(book.chapters))
        worst = [(number, count) for number, count in doubtful.most_common(WORST_CHAPTERS) if count >= max(3, 2 * average)]
        if len(book.chapters) >= 5 and worst:
            named = [(number, translated_title(" ".join(book.chapters[number - 1].title.split()), proofreading.titles)[:60], count) for number, count in worst]
            report("worst_chapters", "Больше всего мест для проверки: " + "; ".join(f"«{title}» — {count}" for _, title, count in named)
                   + ". Начните с этих глав.", error_stream=True,
                   chapters=[{"number": number, "title": title, "doubts": count} for number, title, count in named])

    if partial or fixing:
        # The cache is read as inspect reads it, so the finished part can be saved while the translation goes on.
        writable, state = state, state_for_reading(state)
        batch_count, reader = len(groups), None
        fixes = terms = respelled = None
        proofreading, found = None, io.StringIO()

        def count_batches(amount: int) -> None:
            nonlocal batch_count
            batch_count = amount

        if state.is_file():
            with open_state_readonly(state) as source, closing(sqlite3.connect(":memory:")) as db:
                source.backup(db)
                source.close()
                respelled = Renames.stored(db).changed(renaming)
                reader = Requests(db, settings, inspect_cache=True, fresh_context=args.fresh_context,
                                  leave_failed=args.leave_failed, report_rejections=proofreading_enabled)
                if proofreading_enabled:
                    proofreading = proofread(found, respelled)
                with suppress(CacheMiss):
                    terms, _, fixes = process_book(reader, lambda *_: None, count_batches, proofreading=proofreading, track=fixing, renames=respelled)
        if fixing and (reader is None or not reader.finished):
            raise ValueError("В кеше нет перевода этой книги с такими параметрами запуска, исправлять нечего. Сначала "
                             "переведите книгу или повторите параметры, с которыми она переводилась.")
        if reader is None or not reader.finished:
            report("notice", "В кеше нет готовых пакетов для этих параметров запуска. Выходной файл не создан.",
                   error_stream=True, outputs=[])
            return
        if fixing:
            if fixes is None:
                raise ValueError(f"Перевод книги с этими параметрами не закончен: готово пакетов {reader.finished} из "
                                 f"{batch_count}. Сначала завершите его, затем исправляйте абзацы.")
            if missing := fixes.renames.missing(renaming):
                listed = ", ".join(f"«{name}»" for name in missing)
                if len(missing) == len(renaming):
                    raise ValueError(f"{'Имени' if len(missing) == 1 else 'Имён'} {listed} в готовом переводе нет. Укажите имя так, как оно "
                                     "стоит в книге, в именительном падеже.")
                for name in missing:
                    del fixes.renames.pairs[name]
                report("notice", f"В готовом переводе нет: {listed}. Остальные имена заменены.", error_stream=True)
            if renaming:
                with open_state(writable) as db:
                    fixes.renames.save(db)
                if args.series is not None and (corrected := rename_names(
                        args.series, Renames({old: new for old, new in renaming if new}))):
                    report("series_saved", f"Имён исправлено в файле серии: {corrected}. {args.series}", error_stream=True,
                           path=str(args.series.resolve()), changed=corrected)
            else:
                fix_paragraphs(writable, fixes, terms)
        if fixes is not None:
            _report_renames(report, fixes.renames, [old for old, new in renaming if not new])
        if args.name_list and terms is not None:
            add_name_list(terms, fixes)
        add_footnotes(terms, fixes)
        table = [(save_pairs, table_writer(fixes))] if save_pairs is not None else []
        write_outputs([(output, book.writer(output, args.input)), *table], overwrite)
        printing["saved"] = True
        if partial:
            rest = "" if reader.finished == batch_count else " Остальной текст оставлен на китайском."
            report("partial", f"Готовых пакетов: {reader.finished} из {batch_count}.{rest}", error_stream=True,
                   finished=reader.finished, batches=batch_count)
        report("output", str(output), path=str(output.resolve()), role="result")
        if save_pairs is not None:
            report("output", str(save_pairs), path=str(save_pairs.resolve()), role="pairs")
        if proofreading is not None:
            report_proofreading(proofreading, found)
        return
    update_limit = args.max_total_calls is not None or args.tighten_total_calls is not None
    if not groups and glossary_output is None and not update_limit:
        # Nothing would be asked or written, so no cache file is left next to the book.
        report("requests", "Запросов к модели: 0. Ответов из кеша: 0.", error_stream=True, calls=0, cache_hits=0)
        report("notice", f"Китайский текст для обработки не найден. Выходной файл не создан.{no_chinese(args)}", error_stream=True, outputs=[])
        return
    with ExitStack() as stack:
        db = stack.enter_context(open_state(state))
        stack.enter_context(awake())
        proofreading = spool = None
        if proofreading_enabled:
            spool = stack.enter_context(TemporaryFile(mode="w+t", encoding="utf-8"))
            proofreading = proofread(spool, Renames.stored(db))
        if update_limit and args.json_events:
            report("request_budget_update", "Запись общего лимита…")
        requests = Requests(db, settings, args.max_calls, max_cost=args.max_cost, on_limit=wait if args.wait_for_limit else None, max_total_calls=args.max_total_calls,
                            tighten_total_calls=args.tighten_total_calls, report_rejections=proofreading_enabled,
                            retry_kept_drafts=getattr(args, "retry_kept_drafts", False), on_retry=retry,
                            fresh_context=getattr(args, "fresh_context", False),
                            leave_failed=getattr(args, "leave_failed", False))
        if series_names is not None and args.command == "translate":
            begin(db, series_names)
        initial_attempts = requests.total_calls
        if args.tighten_total_calls is not None:
            budget_message = "Применён наиболее строгий общий лимит."
        elif update_limit:
            budget_message = "Изменение общего лимита сохранено."
        else:
            budget_message = (f"Запросов к модели в прежних запусках: {initial_attempts}." if initial_attempts
                              else "Прежних запросов к модели нет.")
        report("request_budget", budget_message, error_stream=True,
               attempts=initial_attempts, ceiling=requests.total_limit, changed=update_limit, phase="start")
        try:
            glossary, sample, fixes = process_book(requests, progress, proofreading=proofreading, track=mending)
            if mending and proofreading is not None:
                mend_slips(requests, fixes, proofreading, glossary)
        except BaseException:
            if args.command == "translate":
                args.finished = requests.finished
            raise
        finally:
            try:
                db.commit()
                budget = read_request_budget(db)
            except sqlite3.Error:
                budget = None
            attempts, ceiling = budget if budget is not None else (requests.total_calls, requests.total_limit)
            calls = attempts - initial_attempts if budget is not None else requests.calls
            report("requests", f"Запросов к модели: {calls}. Ответов из кеша: {requests.hits}.",
                   error_stream=True, calls=calls, cache_hits=requests.hits)
            label = f"Запросов к модели за все запуски: {attempts}" + (f" из {ceiling}" if ceiling is not None else "")
            report("request_budget", label, error_stream=True, attempts=attempts, ceiling=ceiling, phase="final")
            if requests.backend is not None:
                usage = requests.backend.usage
                if usage.input or usage.output:
                    spent = requests.spent()
                    price = {} if spent is None else {"cost_usd": round(spent, 6)}
                    if settings.provider in PAID_PROVIDERS:
                        with suppress(sqlite3.Error):
                            together = cost(requests.remember_tokens(), settings.prices)
                            if spent is not None and together is not None and together > spent + 0.005:
                                price["book_cost_usd"] = round(together, 6)
                    note = "" if spent is None else f" Это примерно {dollars(spent)} {price_note(settings.prices, usage.by_model)}."
                    note += f" Вместе с прежними запусками книга обошлась примерно в {dollars(price['book_cost_usd'])}." if "book_cost_usd" in price else ""
                    report("usage", f"Токенов по данным провайдера: {usage.input} на входе "
                           f"({usage.cached_input} из кеша провайдера), {usage.output} на выходе.{note}",
                           error_stream=True, input_tokens=usage.input, output_tokens=usage.output,
                           cached_input_tokens=usage.cached_input, **price)
        if preview and requests.calls and not requests.hits and requests.backend is not None:
            # Measured on this very book, so it says more than any general rule. Answers from the cache cost
            # nothing and would make the book look cheaper than it is.
            usage = requests.backend.usage
            whole = sum(len(HAN.findall(unit.source)) for section in book.sections for unit in section)
            tried = sum(len(HAN.findall(piece.text)) for group in groups[offset:offset + limit] for piece in group)
            if usage.input and usage.output and 0 < tried < whole:
                tokens = [round(amount * whole / tried) for amount in (usage.input, usage.output)]
                spent = requests.spent()
                price = {} if spent is None else {"cost_usd": round(spent * whole / tried, 4)}
                note = "" if spent is None else f", около {dollars(spent * whole / tried)}"
                report("projection", f"Вся книга при тех же параметрах: примерно {_rounded(tokens[0])} токенов на входе и "
                       f"{_rounded(tokens[1])} на выходе{note}. Проба охватила {max(1, round(100 * tried / whole))} % текста.",
                       error_stream=True, input_tokens=tokens[0], output_tokens=tokens[1], sample_characters=tried,
                       book_characters=whole, **price)
        if requests.kept_drafts:
            stage_note = ("Адреса этих пакетов есть в сводке вычитки. " if proofreading is not None else
                          "Укажите --proofreading, чтобы получить их адреса. ")
            stage_note += "Чтобы запросить их редактуру снова, добавьте --retry-kept-drafts."
            report("kept_drafts", f"Пакетов, где редактура или сверка не удалась: {requests.kept_drafts}. "
                   f"Для них сохранён черновой перевод. {stage_note}", error_stream=True, batches=requests.kept_drafts)
        if not preview:
            _report_renames(report, fixes.renames)
        if fixes.applied:
            report("fixes", f"Абзацев с исправлениями: {len(fixes.applied)}.", error_stream=True,
                   paragraphs=len(fixes.applied))
            if without := fixes.without_terms(expand_glossary(glossary)):
                shown = ", ".join(f"«{text}»" for text in without[:SITE_LINES_SHOWN])
                report("fixes_outdated", f"Исправленных абзацев без обязательных форм из глоссария: {len(without)}. {shown}. "
                       "Если термин изменился после исправления, исправьте их ещё раз или верните прежний перевод "
                       "параметром --unfix.", error_stream=True, paragraphs=len(without))
        if requests.left:
            shown = ", ".join(f"«{excerpt}»" for excerpt in requests.left[:LEFT_SHOWN])
            more = f" и ещё {len(requests.left) - LEFT_SHOWN}" if len(requests.left) > LEFT_SHOWN else ""
            report("left_untranslated", f"Абзацев, оставшихся на китайском: {len(requests.left)}. {shown}{more}.",
                   error_stream=True, paragraphs=len(requests.left), excerpts=requests.left[:LEFT_SHOWN])
        if not groups:
            # Nothing was translated, so no copy of the original is published under a translated name.
            # A requested glossary is a separate JSON file and is still written.
            outputs = [glossary_output] if glossary_output is not None else []
            if not outputs:
                message = "Китайский текст для обработки не найден. Выходной файл не создан."
            elif operation == "glossary":
                # The glossary command never writes a book, so only the missing new terms are worth saying.
                message = "Китайский текст для обработки не найден. Глоссарий сохранён без новых терминов."
            elif operation == "sample":
                message = "Китайский текст для обработки не найден. Проба не записана, сохранён только глоссарий."
            else:
                message = "Китайский текст для обработки не найден. Книга не записана, сохранён только глоссарий."
            report("notice", message, error_stream=True, outputs=[str(path) for path in outputs])
            if not outputs:
                return
        writers: list[tuple[Path, Callable[[Path], None]]] = []
        if not groups:
            pass  # only the glossary below
        elif sample is not None:
            others = [[line for other in beside for line in other.of(pair.original)] for pair in sample]
            label = settings.models["translate"].name + (" с редактурой" if args.edit else "")
            lines = [(pair.original, _sample_line(pair)) for pair in sample]
            comparison = (side_by_side(lines, label, others) if beside else
                          "\n\n".join(f"{pair.original}\n{_sample_line(pair)}" for pair in sample))
            if beside:
                counts = tally(lines, label, others)
                report("comparison", "Абзацев, которые стоит проверить: "
                       + "; ".join(f"{name} — {doubtful} из {amount}" for name, doubtful, amount in counts) + ".", error_stream=True,
                       samples=[{"name": name, "doubtful": doubtful, "paragraphs": amount} for name, doubtful, amount in counts])
            for other in beside:
                if other.found < len(sample):
                    report("notice", f"В «{other.name}» нет {len(sample) - other.found} из {len(sample)} абзацев этой пробы. "
                           "Возьмите обе пробы из одних и тех же мест книги.", error_stream=True)
            writers.append((output, _text_writer(comparison + ("\n" if comparison else ""))))
        elif not collect:
            if args.name_list:
                add_name_list(glossary, fixes)
            add_footnotes(glossary, fixes)
            writers.append((output, book.writer(output, args.input)))
            if save_pairs is not None:
                writers.append((save_pairs, table_writer(fixes)))
        if glossary_output is not None:
            # A term collected from a TXT line with a control character inside would make the file unreadable.
            readable, kind = {term: entry for term, entry in glossary.items() if not INVALID_TEXT.search(term)}, glossary_output.suffix.lower()
            writers.append((glossary_output, lambda path: write_glossary(path, readable, kind)))
        if save_doubts is not None and proofreading is not None and groups:
            assert spool is not None
            doubts = [row for row in _book_order(spool) if "remark" in row and not proofreading.outdated(row) and (doubts_of is None or row["status"] in doubts_of)]
            rows = [(f"{row['section']}/{row['block']}/{row['part']} · {row['reason']}"
                     + (f"\n{row['translation_excerpt']}" if "translation_excerpt" in row else ""), row["original_excerpt"], row["remark"]) for row in doubts]
            if rows and save_doubts.suffix.lower() == ".html":
                inside = map(_chapters_by_place(book), doubts)
                marked = [Doubt(row["status"], (translated_title(" ".join(book.chapters[number - 1].title.split()), proofreading.titles)[:80] + " · " if number else "")
                                + f"{row['section']}/{row['block']}/{row['part']}", row["reason"], row.get("translation_excerpt", ""), row["original_excerpt"], row["remark"]) for row, number in zip(doubts, inside)]
                writers.append((save_doubts, lambda path: write_page(path, f"Что проверить: {output.name}", f"Мест: {len(marked)}.", marked, Proofreading.ATTENTION)))
            elif rows:
                writers.append((save_doubts, lambda path: write_doubts(path, rows)))
            else:
                outputs.remove(save_doubts)
                report("notice", f"Мест, которые стоит проверить,{' среди этих видов' if doubts_of is not None else ''} не нашлось: список для --fix-file не создан.", error_stream=True)
        try:
            write_outputs(writers, overwrite)
        except OSError as exc:
            raise ValueError(f"Не удалось записать результат: {os_error(exc)}. Ответы модели сохранены в кеше: устраните "
                             "причину и запустите снова, новых запросов не будет.") from exc
        printing["saved"] = True
        if sample_pairs:
            if glossary:
                report("sample_glossary", "", glossary=glossary)
            for place, pair in enumerate(sample):
                versions: dict = ({"draft": pair.draft, "edited": pair.edited, "review_choice": pair.review_choice}
                                  if sample_versions else {})
                if beside:
                    versions["beside"] = others[place]
                report("sample_pair", "", original=pair.original, translation=pair.translation, **versions)
        if args.series is not None and args.command == "translate":
            try:
                added = add_names(args.series, glossary, fixes.renames)
            except (OSError, ValueError) as exc:
                # The book is ready, and the names are still in its cache for the next run.
                report("notice", f"Имена не добавлены в файл серии: {os_error(exc) if isinstance(exc, OSError) else exc} "
                       "Запустите перевод ещё раз, новых запросов не будет.", error_stream=True)
            else:
                if added:
                    report("series_saved", f"Новых имён в файле серии: {added}. {args.series}", error_stream=True,
                           path=str(args.series.resolve()), added=added)
        for path in outputs:
            # The extra --save-glossary file is told apart from the result, which may be missing.
            role = "glossary" if not collect and path == glossary_output else "doubts" if path == save_doubts else "pairs" if path == save_pairs else "result"
            report("output", str(path), path=str(path.resolve()), role=role)
        if until is not None and args.command == "translate" and (left := len(book.chapters) - until) > 0:
            step = until - from_chapter + 1
            following = until + step if left > step else None
            start = f"--from-chapter {until + 1}" if from_chapter > 1 else ""
            until_there = f"--until-chapter {following}" if following is not None else ""
            report("chapters_left", f"Осталось глав: {left}. Чтобы читать дальше, повторите команду "
                   + (f"с {' '.join(filter(None, (start, until_there)))}." if start or until_there else "без --until-chapter."),
                   error_stream=True, left=left, next=following)
        if proofreading is not None and spool is not None and groups:
            report_proofreading(proofreading, spool)


_STAGE_ORDER = {"glossary": 0, "translate": 1, "edit": 2, "review": 3}


def _book_order(spool: IO[str]) -> Iterator[dict]:
    """The proofreading rows in book order and, within a part, in stage order; ties keep the order they came in.

    The glossary runs before the translation and the batches of parallel chapters finish in any order, so the
    spool holds the rows in the order of the work. Only the keys are kept in memory; each row is read again.
    """
    spool.seek(0)
    keys: list[tuple[int, int, int, int, int, int]] = []
    while True:
        offset = spool.tell()
        line = spool.readline()
        if not line:
            break
        row = json.loads(line)
        keys.append((row["section"], row["block"], row["part"], _STAGE_ORDER.get(row["stage"], len(_STAGE_ORDER)),
                     len(keys), offset))
    for *_, offset in sorted(keys):
        spool.seek(offset)
        yield json.loads(spool.readline())


_SYMLINK_LOOP = "Symlink loop from "


def _json_events_requested(argv: list[str]) -> bool:
    # argparse also accepts an unambiguous abbreviation such as --json.
    options = argv[:argv.index("--")] if "--" in argv else argv
    return any(len(name) > 2 and "--json-events".startswith(name)
               for name in (option.split("=", 1)[0] for option in options))


# The width of the progress shown on the last line of a terminal, which the next progress overwrites.
_passing_width = 0


def _finish_line() -> None:
    global _passing_width
    if _passing_width:
        _passing_width = 0
        print(file=sys.stderr, flush=True)


def _say(message: str, stream: TextIO, *, passing: bool = False) -> None:
    """Print a message. In a terminal a passing one keeps to a single line, so hundreds of batches leave one."""
    global _passing_width
    if passing and stream.isatty() and len(message) < shutil.get_terminal_size().columns:
        # Spaces cover what is left of a longer message; not every Windows console knows how to clear a line.
        print("\r" + message.ljust(_passing_width), end="", file=stream, flush=True)
        _passing_width = len(message)
        return
    _finish_line()
    print(message, file=stream, flush=True)


def _silence_streams() -> None:
    """Replace a standard stream that can no longer be written, such as a file on a full disk, so that the
    flush at exit does not fail again and change the exit code."""
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        try:
            stream.flush()
        except (OSError, ValueError):
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115


def _discard_output() -> None:
    # Further writes to a closed pipe, including the flush at exit, must not raise again.
    # Only a pipe or socket is replaced, so a terminal, a file or a caller's stream stays as it was.
    for stream in (sys.stdout, sys.stderr):
        try:
            descriptor = stream.fileno()
            mode = os.fstat(descriptor).st_mode
        except (AttributeError, OSError, ValueError):
            continue
        if not (stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode)) or _pipe_is_open(descriptor):
            continue
        devnull = os.open(os.devnull, os.O_WRONLY)
        try:
            os.dup2(devnull, descriptor)
        except OSError:
            pass
        finally:
            os.close(devnull)


def _pipe_is_open(descriptor: int) -> bool:
    """Whether the reading end of a pipe is still there; unknown counts as gone."""
    if os.name != "posix":
        return False
    import select

    poller = select.poll()
    poller.register(descriptor, select.POLLOUT)
    return not any(events & (select.POLLERR | select.POLLHUP) for _, events in poller.poll(0))


def _file_error(exc: OSError) -> str:
    return f"Ошибка: {os_error(exc)}"


def _install_termination_handlers() -> dict[int, object]:
    def terminate(signum, frame):
        raise _Terminated

    previous: dict[int, object] = {}
    if threading.current_thread() is not threading.main_thread():
        return previous
    for name in ("SIGTERM", "SIGHUP"):
        number = getattr(signal, name, None)
        if number is None:
            continue
        try:
            if signal.getsignal(number) == signal.SIG_IGN:
                # nohup asked for the run to outlive the terminal.
                continue
            previous[number] = signal.signal(number, terminate)
        except (OSError, ValueError):
            pass
    return previous


def _supervise(arguments: list[str]) -> int:
    """Run a provider supervisor inside a packaged app, which starts it as app --provider-supervisor KIND ..."""
    kind, rest = (arguments[0], arguments[1:]) if arguments else ("", [])
    if kind == "posix":
        from . import posix_job
        posix_job.main(rest)
        return 0
    if kind == "windows" and len(rest) >= 2:
        from . import windows_job
        return windows_job.main(int(rest[0]), Path(rest[1]), rest[2:])
    print("Неизвестный режим запуска провайдера.", file=sys.stderr)
    return 2


def _run_all(args: argparse.Namespace) -> None:
    """The command; for a folder with several books, the command for each of them in turn."""
    folder: Path | None = getattr(args, "input", None)
    books = shelf(folder, args.encoding) if args.command in ("translate", "inspect") and folder is not None and folder.is_dir() and book_suffix(folder) not in BOOK_FORMATS else []
    if folder is None or not books:
        _run(args)
        return
    given = [option for option in ("output", "state", "txt_map", "ready", "fix", "fix_file", "unfix", "cover", "title", "author", "save_pairs", "save_doubts", "save_glossary", "save_fixes", "chapter", "chapter_file")
             if getattr(args, option, None)]
    if given:
        raise UsageError(f"--{given[0].replace('_', '-')} применяется к одной книге, а в папке «{folder.name}» их {len(books)}.")
    settings = dict(vars(args))
    for number, book in enumerate(books, 1):
        vars(args).update(settings, input=book)
        ready = default_output(joined_name(book) if book.suffix.lower() in PAGE_SUFFIXES else book, "translate", bilingual=getattr(args, "bilingual", False),
                               until=getattr(args, "until_chapter", None), first=getattr(args, "from_chapter", None) or 1)
        done = args.command == "translate" and not args.force and not getattr(args, "partial", False) and ready.exists()
        message = f"Книга {number} из {len(books)}: {book.name}" + (". Перевод уже есть, пропущена." if done else "")
        if args.json_events:
            print(json.dumps({"event": "book", "message": message, "number": number, "total": len(books), "path": str(book), "ready": done}, ensure_ascii=False), flush=True)
        else:
            _say(message, sys.stderr)
        if not done:
            _run(args)


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments[:1] == [SUPERVISOR_FLAG]:
        # Its standard streams belong to the provider, so nothing is printed or reconfigured first.
        return _supervise(arguments[1:])
    configure_output()
    _Parser.json_events = _json_events_requested(arguments)
    try:
        with russian_argparse():
            args = _parser().parse_args(arguments)
    finally:
        _Parser.json_events = False

    def failure(event: str, message: str, **fields) -> None:
        finished = getattr(args, "finished", 0)
        if finished:
            fields["finished"] = finished
            if not args.json_events:
                message += f"\nГотовых пакетов: {finished}. Готовую часть книги сохранит та же команда с --partial."
        try:
            with _OUTPUT_LOCK:
                if args.json_events:
                    print(json.dumps({"event": event, "message": message, **fields}, ensure_ascii=False), flush=True)
                else:
                    _say(message, sys.stderr)
        except (BrokenPipeError, ValueError):
            # The reader is gone, for example after | head or a crashed window.
            _discard_output()
        except OSError:
            # Messages redirected to a full disk: the exit code still tells what happened.
            _silence_streams()

    previous_handlers = _install_termination_handlers()
    try:
        _run_all(args)
    except KeyboardInterrupt:
        failure("cancelled", "Прервано. Полученные ответы сохранены в кеше: следующий запуск продолжит с места остановки."
                if getattr(args, "command", None) in ("translate", "sample", "glossary") else "Прервано.")
        return 130
    except BrokenPipeError:
        _discard_output()
        return 141
    except BudgetExceeded as exc:
        message = str(exc)
        if exc.option is not None and not args.json_events:
            message += f" Параметр командной строки: {exc.option}."
        failure("budget", message, **({"option": exc.option} if exc.option is not None else {}))
        return 3
    except AuthenticationError as exc:
        failure("authentication", str(exc))
        return 4
    except UsageError as exc:
        failure("usage_error", f"Ошибка команды: {exc}")
        return 2
    except RecursionError:
        failure("error", "Ошибка: входные данные содержат слишком глубокую вложенность.")
        return 1
    except OSError as exc:
        failure("error", _file_error(exc))
        return 1
    except etree.XMLSyntaxError as exc:
        failure("error", f"Ошибка: не удалось разобрать XML: {xml_error(exc)}.")
        return 1
    except UnicodeDecodeError as exc:
        failure("error", f"Ошибка: {decode_error(exc, exc.encoding)}")
        return 1
    except json.JSONDecodeError as exc:
        failure("error", f"Ошибка: файл {json_error(exc)}.")
        return 1
    except (zipfile.BadZipFile, zlib.error) as exc:
        failure("error", f"Ошибка: {archive_error(exc)}")
        return 1
    except sqlite3.Error as exc:
        failure("error", f"Ошибка: {_cache_error(exc, getattr(args, 'cache_file', None))}")
        return 1
    except (ValueError, LookupError, EOFError) as exc:
        message, option = f"Ошибка: {exc}", {}
        if isinstance(exc, UsageLimit) and args.command in ("translate", "sample", "glossary"):
            message += (" Готовые ответы сохранены в кеше: после сброса лимита запустите снова, и работа продолжится "
                        "с места остановки.")
            if exc.resets_at is not None and not args.wait_for_limit:
                option = {"option": "--wait-for-limit"}
                if not args.json_events:
                    message += " С параметром --wait-for-limit перевод дождётся сброса сам."
        if isinstance(exc, TransientProviderError) and getattr(args, "wait_for_limit", None) is False:
            message += " Готовые ответы сохранены в кеше: запустите снова, и работа продолжится с места остановки."
            option = {"option": "--wait-for-limit"}
            if not args.json_events:
                message += " С параметром --wait-for-limit перевод будет ждать связи до двух часов."
        if isinstance(exc, ParagraphFailed):
            option = {"option": "--leave-failed"}
            if not args.json_events:
                message += " С параметром --leave-failed этот абзац останется на китайском, а перевод продолжится."
        failure("error", message, **option)
        return 1
    except Exception as exc:
        if isinstance(exc, RuntimeError) and str(exc).startswith(_SYMLINK_LOOP):
            # Path.resolve() before Python 3.13 reports a symlink loop this way rather than as OSError(ELOOP).
            loop = str(exc).removeprefix(_SYMLINK_LOOP).strip("'")
            failure("error", f"Ошибка: циклическая символическая ссылка: {loop}")
            return 1
        # The last line of defence: a program reading --json-events still gets an event, not just a traceback.
        try:
            _finish_line()
            traceback.print_exc()
        except OSError:
            pass
        failure("error", f"Внутренняя ошибка: {type(exc).__name__}: {exc}", internal=True)
        return 1
    finally:
        for number, handler in previous_handlers.items():
            signal.signal(number, handler)  # type: ignore[arg-type]
    return 0


def _rounded(amount: int) -> str:
    """Two digits are all that an estimate is good for: 1,9 млн, 840 тыс., 3,2 тыс."""
    amount = round(amount, 2 - len(str(amount)))
    for size, name in ((1_000_000, "млн"), (1_000, "тыс.")):
        if amount >= size:
            return f"{amount / size:g} {name}".replace(".", ",", 1) if amount % size else f"{amount // size} {name}"
    return str(amount)


def _pause_text(delay: float) -> str:
    return f"{delay:g} с" if delay < 120 else f"{delay / 60:.0f} мин"


def _cache_error(exc: sqlite3.Error, path: Path | None) -> str:
    text = sqlite_error(exc)
    if path is None:
        return text
    if not any(phrase in str(exc) for phrase in ("malformed", "not a database")):
        # The cache beside the book is a hidden file the user never chose, so its name says what to fix.
        return f"{text}: {path}"
    return f"{text}: {path}. Если удалить этот файл, ответы, полученные раньше, придётся запросить заново."


_CHAPTER_NUMBER = re.compile(f"第({NUMBER})[章回节節话話]")


def _part_name(titles: Sequence[str], first: int, last: int) -> str:
    """«главы 51–100» by the numbers in the headings, which a preface puts apart from the places in the list."""
    numbers = [_integer(found[-1]) if (found := _CHAPTER_NUMBER.findall(title)) else None for title in titles]
    if numbers[0] is None and first == 1:
        numbers[0] = 1
    start, end = numbers if None not in numbers else (first, last)
    return f"глава {start}" if start == end else f"главы {start}–{end}"


def _report_renames(report: Callable[..., None], renames: Renames, undone: Sequence[str] = ()) -> None:
    if undone:
        report("renames", f"Прежнее написание возвращено: {', '.join(f'«{old}»' for old in undone)}.", error_stream=True, names=[])
    if names := [(old, renames.pairs[old], renames.found[old]) for old in renames.pairs if renames.found[old]]:
        shown = ", ".join(f"«{old}» → «{new}» ({amount})" for old, new, amount in names[:NAME_DOUBTS_SHOWN])
        more = f" и ещё {len(names) - NAME_DOUBTS_SHOWN}" if len(names) > NAME_DOUBTS_SHOWN else ""
        report("renames", f"Заменены имена: {shown}{more}.", error_stream=True,
               names=[{"old": old, "new": new, "places": amount} for old, new, amount in names])


def _unite_books(args: argparse.Namespace, report: Callable[..., None]) -> None:
    books: list[Path] = []
    for path in named_by(args.books):
        if path.is_dir():
            books += [path] if holds_chapters(path) else books_in(path)
        elif path.is_file():
            books.append(path)
        else:
            raise UsageError(missing_book(path))
    output: Path = args.output
    if book_suffix(output) == ".pdf" and not can_print():
        raise UsageError(NEEDS_QT)
    if book_suffix(output) not in BOOK_FORMATS or output.is_dir():
        raise UsageError(f"Общая книга сохраняется в одном из форматов: {', '.join(BOOK_FORMATS)}.")
    if args.cover is not None:
        if book_suffix(output) in (".txt", ".zip"):
            raise UsageError(f"--cover: файл {book_suffix(output)} не хранит обложку. Укажите в --output книгу EPUB, FB2, DOCX, HTML или PDF.")
        if not args.cover.is_file():
            raise UsageError(f"Файл обложки не найден: {args.cover}")
    title, author = (" ".join(INVALID_TEXT.sub(" ", text or "").split()) for text in (args.title, args.author))
    try:
        wanted = [parse_rename(text) for text in args.rename]
        if empty := next((old for old, new in wanted if not new), None):
            raise ValueError(f"не сказано, как писать «{empty}».")
    except ValueError as exc:
        raise UsageError(f"--rename: {exc}") from None
    renames = Renames({old: new for old, new in wanted if new})
    parts = volumes(books)
    apart = {old: new for old, new in names_apart(parts).items() if old not in renames.pairs}
    book = renamed(unite(parts, title, author), renames)
    if missing := renames.missing(wanted):
        raise ValueError(f"В книге нет имени: {', '.join(f'«{old}»' for old in missing)}. Укажите его так, как оно написано в переводе, в именительном падеже.")
    if args.cover is not None:
        book.cover = read_cover(args.cover)
    chinese = 0
    if args.without_original:
        book, chinese = without_original(book)
        if chinese and not any(CYRILLIC.search(line) for section in book.sections for line in (section.title, *section.paragraphs)):
            raise ValueError("Кроме китайского, в книге ничего нет: --without-original оставляет перевод из двуязычной книги.")
    if args.tidy:
        book, gone = without_site_lines(book)
        with counted("Исправлено абзацев", args.json_events):
            book, changed = tidied(book)
    files = files_of(book, output, args.chapters_per_file)
    paths = [path for path, _ in files]
    validate_job_paths([*books, *([args.cover] if args.cover is not None else [])], None, paths, args.force)
    write_outputs(files, args.force)
    chapters = sum(bool(section.title) for section in book.sections)
    report("united", f"{f'Собрано книг: {len(books)}' if len(books) > 1 else 'Книга собрана из глав папки' if books[0].is_dir() else 'Книга сохранена в другом формате'}, заголовков: {chapters}. Название: «{book.title}».", error_stream=True, books=[path.name for path in books],
           chapters=chapters, title=book.title)
    if args.without_original:
        report("original_left_out", f"Убрано абзацев на китайском: {chinese}." if chinese else "Абзацев на китайском в книге нет.", error_stream=True, paragraphs=chinese)
    _report_renames(report, renames)
    if apart:
        shown = ", ".join(f"«{old}» и «{new}»" for old, new in list(apart.items())[:NAME_DOUBTS_SHOWN])
        options = " ".join(f'--rename "{old}={new}"' for old, new in apart.items())
        report("rename_advice", f"В книгах имена пишутся по-разному: {shown}. Одинаково их напишет та же команда с {options}.", error_stream=True,
               pairs=[{"old": old, "new": new} for old, new in apart.items()])
    if args.tidy:
        shown = "; ".join(f"«{line[:60]}»" for line in dict.fromkeys(gone[:NAME_DOUBTS_SHOWN]))
        report("tidied", (f"Приведено в порядок абзацев: {changed}." if changed else "Тире, кавычки и абзацы уже в порядке.")
               + (f" Убрано строк сайта: {len(gone)} ({shown}{' и другие' if len(gone) > NAME_DOUBTS_SHOWN else ''})." if gone else ""),
               error_stream=True, paragraphs=changed, **({"site_lines": len(gone)} if gone else {}))
    for path in paths:
        report("output", str(path), path=str(path.resolve()), role="book")


def _check_translation(args: argparse.Namespace, report: Callable[..., None]) -> None:
    """The places of a ready translation that say something else than the original, and the paragraphs that it has lost."""
    books = [args.original, *([args.translation] if args.translation is not None else [])]
    for book in books:
        if not book.exists():
            raise UsageError(missing_book(book))
    if args.seen is not None and not args.seen.is_file():
        raise UsageError(f"Прежний список мест не найден: {args.seen}")
    save_pairs, save_glossary = args.save_pairs, args.save_glossary
    if args.output is not None and args.output.suffix.lower() not in PLACES:
        raise UsageError(f"Список мест сохраняется в файл {', '.join(PLACES)}.")
    if save_pairs is not None and save_pairs.suffix.lower() not in TABLES:
        raise UsageError(f"--save-pairs сохраняет таблицу {', '.join(TABLES)}.")
    if save_glossary is not None and save_glossary.suffix.lower() not in GLOSSARY_FILES:
        raise UsageError(f"--save-glossary сохраняет глоссарий {', '.join(GLOSSARY_FILES)}.")
    if args.translation is None and (save_pairs, save_glossary, args.glossary) != (None, None, None) and args.original.exists() and bilingual(args.original):
        # The original stands in the book itself.
        args.translation = args.original
    if args.translation is None and (save_pairs, save_glossary, args.glossary) != (None, None, None):
        raise UsageError("--glossary, --save-glossary и --save-pairs нужен оригинал: check ОРИГИНАЛ ПЕРЕВОД.")
    if targets := [path for path in (args.output, save_pairs, save_glossary) if path is not None]:
        validate_job_paths([*books, *([args.glossary] if args.glossary else [])], None, targets, args.force)
    # Read first: the new list may take its place.
    seen = seen_places(args.seen) if args.seen is not None else None
    with counted("Проверено абзацев", args.json_events):
        check = Check(args.original, args.translation, args.encoding, args.glossary) if args.translation is not None else OwnCheck(args.original)
    if seen is not None:
        check.leave_out(seen)
    if args.output is None or args.json_events:
        for pair, kind, reason in check.found:
            message = place_text(pair, reason)
            report("check_item", message if args.json_events else f"\n{message}", chapter=pair.chapter, paragraph=pair.place, status=kind, reason=explained(reason),
                   translation=pair.translation[:1000], original=pair.source[:500])
    outputs = [(path, writer, role) for path, writer, role in (
        (args.output, check.write_places, "check"), (save_pairs, check.write_table, "pairs"), (save_glossary, check.write_names, "glossary"))
        if path is not None]
    if outputs:
        # The temporary file has another name, so the format is told by the one that the user gave.
        write_outputs([(path, partial(writer, kind=path.suffix.lower())) for path, writer, _ in outputs], args.force)
    report("checked", check.summary(), error_stream=True, paragraphs=check.paragraphs, translated=check.translated, doubts=len(check.found),
           kinds=dict(check.kinds.most_common()), matched=round(check.matched, 3),
           **({"known": check.left_out[0], "gone": check.left_out[1]} if check.left_out else {}))
    if isinstance(check, OwnCheck):
        amount, stem = untidy(args.original), args.original.stem.removesuffix(".ru")
        command = f'ai-translator unite "{args.original}" -o "{stem}.new.epub"' + (" --tidy" if amount else "")
        if check.renames:
            options = " ".join(f'--rename "{written}={usual}"' for written, usual in check.renames.items())
            report("rename_advice", f"Имена во всём переводе исправит команда: {command} {options}.", error_stream=True,
                   pairs=[{"old": written, "new": usual} for written, usual in check.renames.items()])
        if amount:
            report("tidy_advice", f"Абзацев с опечатками, строками сайта, тире или кавычками не по-русски: {amount}. "
                   + ("Их исправит та же команда." if check.renames else f"Их исправит команда: {command}."), error_stream=True, paragraphs=amount)
    if check.unfinished is not None:
        number, total, heading = check.unfinished
        glossary = f' --glossary "{save_glossary}"' if save_glossary is not None else ""
        report("check_unfinished", f"Перевод кончается перед главой «{heading[:80]}», это {number} из {total}. Готовые главы возьмёт, а остальное переведёт "
               f'translate "{args.original}" --ready "{args.translation}"{glossary}.', error_stream=True, chapter=number, total=total, title=heading)
    if check.mendable:
        report("check_mendable", f"Мест, где изменился смысл или число: {check.mendable}. Модель переведёт заново только их, а остальное оставит как есть: "
               f'translate "{args.original}" --ready "{args.translation}" --mend-of {",".join(MENDABLE)}.', error_stream=True, paragraphs=check.mendable)
    if save_glossary is not None:
        names = ", ".join(f"{term} «{name}»" for term, name in list(check.names.items())[:NAME_DOUBTS_SHOWN])
        more = f" и ещё {len(check.names) - NAME_DOUBTS_SHOWN}" if len(check.names) > NAME_DOUBTS_SHOWN else ""
        report("names_learned", f"Найдено имён и названий: {len(check.names)} ({names}{more}). Просмотрите глоссарий перед переводом следующего тома."
               if check.names else "Новых имён, которые повторяются в переводе, не нашлось.", error_stream=True, names=check.names)
    for path, _, role in outputs:
        report("output", str(path), path=str(path.resolve()), role=role)


def _text_writer(text: str) -> Callable[[Path], None]:
    def write(path: Path) -> None:
        path.write_text(text, encoding="utf-8")

    return write


def _sample_line(pair: SamplePair) -> str:
    """The translation of a one-line original stays on one line, so each pair keeps its two lines."""
    if "\n" in pair.original:
        return pair.translation
    return " ".join(part.strip() for part in pair.translation.splitlines() if part.strip())


if __name__ == "__main__":
    raise SystemExit(main())
