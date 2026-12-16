"""Russian descriptions of parser and codec errors, which the libraries report in English."""

import codecs
import json
import re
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


def toml_error(exc: tomllib.TOMLDecodeError) -> str:
    line, column = getattr(exc, "lineno", None), getattr(exc, "colno", None)
    if line is None and (match := _TOML_POSITION.search(str(exc))):
        line, column = int(match[1]), int(match[2])
    where = _position(line, column)
    return f"ошибка синтаксиса TOML ({where})" if where else "ошибка синтаксиса TOML"


def text_codec(encoding: str) -> str:
    """The canonical name of a text encoding, or a Russian ValueError for an unknown or binary codec."""
    try:
        info = codecs.lookup(encoding)
    except (LookupError, ValueError):
        raise ValueError(f"Неизвестная кодировка: {encoding}. Например: utf-8, gb18030, big5.") from None
    if not getattr(info, "_is_text_encoding", True):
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
        return message
    if match := _BAD_CRC.search(message):
        return f"архив повреждён: контрольная сумма файла {match[1]} не совпадает."
    if isinstance(exc, zlib.error):
        return "архив повреждён: не удалось распаковать сжатые данные."
    return "архив повреждён или не является ZIP-файлом."
