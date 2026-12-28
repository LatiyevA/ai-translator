"""Russian descriptions of parser and codec errors, which the libraries report in English."""

import codecs
import errno
import json
import re
import sqlite3
import tomllib
import zipfile
import zlib

_TOML_POSITION = re.compile(r"\(at line (\d+), column (\d+)\)")
# The most common libxml2 messages; anything else is reported as a markup error with its position.
_XML_MESSAGES = (
    ("Document is empty", "файл пуст"),
    ("Opening and ending tag mismatch", "открывающий и закрывающий теги не совпадают"),
    ("Premature end of data", "файл обрывается раньше конца разметки"),
    ("EndTag: '</' not found", "файл обрывается раньше конца разметки"),
    ("Extra content at the end of the document", "лишние данные после конца документа"),
    ("Start tag expected", "ожидался открывающий тег"),
    ("Couldn't find end of Start Tag", "тег не закрыт"),
    ("EntityRef: expecting ';'", "после знака & нет точки с запятой"),
    # "Namespace prefix x on y is not defined" also ends in "not defined", so it is matched first.
    ("Namespace prefix", "не объявлен префикс пространства имён"),
    ("not defined", "неизвестная именованная сущность"),
    ("xmlParseCharRef", "недопустимая ссылка на символ"),
    ("invalid xmlChar value", "недопустимая ссылка на символ"),
    ("PCDATA invalid Char value", "недопустимый управляющий символ"),
    ("Char 0x", "недопустимый управляющий символ"),
    ("not proper UTF-8", "байты не соответствуют кодировке UTF-8"),
    ("Invalid bytes in character encoding", "байты не соответствуют кодировке файла"),
    ("Unsupported encoding", "неподдерживаемая кодировка в объявлении XML"),
    ("AttValue", "ошибка в значении атрибута"),
    ("attributes construct error", "ошибка в атрибутах тега"),
    ("Attribute", "ошибка в атрибутах тега"),
    ("Huge input lookup", "слишком большой текстовый узел"),
    ("Text node too long", "слишком большой текстовый узел"),
)


def _position(line: int | None, column: int | None) -> str:
    if not line:
        return ""
    return f"строка {line}, столбец {column}" if column else f"строка {line}"


def xml_error(exc: Exception) -> str:
    """'строка 3, столбец 7: теги не совпадают' for an lxml XMLSyntaxError."""
    message = str(getattr(exc, "msg", None) or exc)
    description = next((russian for english, russian in _XML_MESSAGES if english in message), "ошибка разметки")
    position = getattr(exc, "position", None) or (getattr(exc, "lineno", None), None)
    where = _position(*position[:2])
    return f"{where}: {description}" if where else description


def json_error(exc: json.JSONDecodeError) -> str:
    """'не является корректным JSON (строка 1, столбец 1)', to follow the name of the file."""
    return f"не является корректным JSON ({_position(exc.lineno, exc.colno)})"


_TOML_MESSAGES = (
    ("Cannot overwrite a value", "значение задано повторно"),
    ("Cannot declare", "таблица объявлена повторно"),
    ("Unterminated string", "строка не закрыта кавычками"),
    ("Invalid value", "нет значения или оно записано неверно"),
)


def toml_error(exc: tomllib.TOMLDecodeError) -> str:
    message = str(getattr(exc, "msg", None) or exc)
    line, column = getattr(exc, "lineno", None), getattr(exc, "colno", None)
    if line is None and (match := _TOML_POSITION.search(str(exc))):
        line, column = int(match[1]), int(match[2])
    where = _position(line, column)
    if not where and "at end of document" in str(exc):
        where = "в конце файла"
    details = [where] if where else []
    details += [russian for english, russian in _TOML_MESSAGES if message.startswith(english)][:1]
    return f"ошибка синтаксиса TOML ({', '.join(details)})" if details else "ошибка синтаксиса TOML"


_PSEUDO_CODECS = frozenset({"undefined", "unicode-escape", "raw-unicode-escape", "charmap", "idna", "punycode"})


def text_codec(encoding: str) -> str:
    """The canonical name of a text encoding, or a Russian ValueError for an unknown or binary codec."""
    try:
        info = codecs.lookup(encoding)
    except (LookupError, ValueError):
        raise ValueError(f"Неизвестная кодировка: {encoding}. Например: utf-8, gb18030, big5.") from None
    # These pass as text codecs but turn a book's bytes into escapes or Latin-1 noise, or fail with an English error.
    if not getattr(info, "_is_text_encoding", True) or info.name in _PSEUDO_CODECS:
        raise ValueError(f"{encoding} не является текстовой кодировкой. Например: utf-8, gb18030, big5.")
    return info.name


def decode_error(exc: UnicodeDecodeError, encoding: str) -> str:
    return (f"Файл не читается в кодировке {encoding}: недопустимые байты на позиции {exc.start}. "
            "Укажите другую кодировку или уберите параметр, чтобы определить её автоматически.")


_BAD_CRC = re.compile(r"Bad CRC-32 for file '(.+)'")
_CYRILLIC = re.compile("[А-Яа-яЁё]")


def archive_error(exc: zipfile.BadZipFile | zlib.error) -> str:
    """A damaged ZIP (EPUB, FB2.ZIP) described in Russian; messages of this program pass through unchanged."""
    message = str(exc)
    if _CYRILLIC.search(message):
        return f"{message} Файл повреждён или скачан не полностью, скачайте книгу заново."
    if match := _BAD_CRC.search(message):
        return f"архив повреждён: контрольная сумма файла {match[1]} не совпадает. Скачайте книгу заново."
    if isinstance(exc, zlib.error):
        return "архив повреждён: не удалось распаковать сжатые данные."
    return "файл повреждён или скачан не полностью: внутри нет архива, из которого состоит книга. Скачайте книгу заново."


_OS_ERRORS = {
    "ENOSPC": "на диске закончилось место",
    "EDQUOT": "превышена дисковая квота",
    "EROFS": "диск доступен только для чтения",
    "ENAMETOOLONG": "слишком длинное имя файла или путь",
    "EMFILE": "открыто слишком много файлов",
    "ENFILE": "открыто слишком много файлов",
    "EIO": "ошибка чтения или записи диска",
    "EBUSY": "файл занят другой программой",
    "ENOTDIR": "часть пути не является папкой",
    "EEXIST": "файл уже существует",
    "ENOENT": "файл или папка не найдены",
    "EACCES": "нет доступа к файлу или папке",
    "EPERM": "нет доступа к файлу или папке",
    "EISDIR": "ожидался файл, а указана папка",
    "ELOOP": "циклическая символическая ссылка",
    "EFBIG": "файл слишком большой для этого диска или ограничения системы",
}
# Windows reports a file held open by another program as a permission error with its own code.
_WINDOWS_ERRORS = {32: "файл открыт в другой программе", 33: "файл открыт в другой программе",
                   112: "на диске закончилось место"}


def os_error(exc: OSError, *, named: bool = True) -> str:
    """'на диске закончилось место: book.ru.epub' for an OSError, in place of the English strerror."""
    names = {getattr(errno, name, None): text for name, text in _OS_ERRORS.items()}
    description = (_WINDOWS_ERRORS.get(getattr(exc, "winerror", None) or 0)
                   or names.get(exc.errno) or exc.strerror or str(exc))
    # A rename or replace reports its own temporary file first; the second name is the file the user chose.
    name = exc.filename2 if getattr(exc, "filename2", None) is not None else exc.filename
    return f"{description}: {name}" if named and name is not None else description


# SQLite's own wording for the failures a user can do something about.
_SQLITE_ERRORS = (
    ("database is locked", "кеш занят другим запуском переводчика; дождитесь его окончания"),
    ("database disk image is malformed", "файл кеша повреждён"),
    ("file is not a database", "файл кеша не является базой SQLite"),
    ("unable to open database file", "не удалось открыть файл кеша"),
    ("disk I/O error", "ошибка чтения или записи диска при работе с кешем"),
    ("database or disk is full", "на диске закончилось место для кеша"),
    ("attempt to write a readonly database", "файл кеша доступен только для чтения"),
)


def sqlite_error(exc: sqlite3.Error) -> str:
    """'кеш занят другим запуском переводчика…' in place of SQLite's English message."""
    message = str(exc)
    for needle, text in _SQLITE_ERRORS:
        if needle in message:
            return text
    return f"ошибка базы кеша ({message})"


def describe(exc: BaseException) -> str:
    """The text of an error for a message: OSError and SQLite errors in Russian, anything else as it reads."""
    if isinstance(exc, OSError):
        return os_error(exc)
    if isinstance(exc, sqlite3.Error):
        return sqlite_error(exc)
    if isinstance(exc, RecursionError):
        return "Файл содержит слишком глубокую вложенность."
    return str(exc)
