"""Which language a book is in, told before the first paid request: the program translates from Chinese, and Japanese has Chinese characters too."""

import re
import zipfile
import zlib
from collections.abc import Iterable
from pathlib import Path

from .markup import HAN

_KANA = re.compile("[\u3041-\u3096\u30a1-\u30fa]")
_HANGUL = re.compile("[\uac00-\ud7a3]")
_CYRILLIC, _LATIN = re.compile("[А-Яа-яЁё]"), re.compile("[A-Za-z]")
# Names and cries in kana are common in Chinese novels about Japan; so many of them are the language itself.
_ENOUGH, _SHARE = 10, 0.25
_LOOKED_AT = 200_000
_BESIDE = 100


def _amounts(texts: Iterable[str]) -> dict[str, int]:
    found = {"han": 0, "kana": 0, "hangul": 0, "cyrillic": 0, "latin": 0}
    seen = 0
    for text in texts:
        for name, pattern in (("han", HAN), ("kana", _KANA), ("hangul", _HANGUL), ("cyrillic", _CYRILLIC), ("latin", _LATIN)):
            found[name] += len(pattern.findall(text))
        seen += len(text)
        if seen > _LOOKED_AT:
            break
    return found


def other_original(texts: Iterable[str]) -> str | None:
    """The language of a book that has Chinese characters and is not Chinese, in the prepositional case."""
    found = _amounts(texts)
    for name, language in (("kana", "японском"), ("hangul", "корейском")):
        if found[name] >= _ENOUGH and found[name] >= _SHARE * (found[name] + found["han"]):
            return language
    return None


def why_no_chinese(texts: Iterable[str]) -> str:
    """What the book has instead of Chinese and what may be done with it."""
    found = _amounts(texts)
    if not any(found.values()):
        return " В книге нет ни одной буквы." if found else ""
    most = max(found, key=lambda name: found[name])
    if most == "cyrillic":
        return " Книга уже на русском. Готовый перевод проверяет команда check, в другой формат его сохраняет unite."
    if most == "latin":
        return " Книга написана латиницей, а программа переводит с китайского."
    return " Книга на японском, а программа переводит с китайского." if most == "kana" else " Книга на корейском, а программа переводит с китайского." if most == "hangul" else ""


def _sample(path: Path) -> str:
    """The beginning of a TXT or an FB2, or the longest page of an EPUB."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            pages = [item for item in archive.infolist() if item.filename.lower().endswith((".xhtml", ".html", ".htm", ".fb2"))]
            if not pages:
                return ""
            with archive.open(max(pages, key=lambda item: item.file_size)) as page:
                data = page.read(2 * _LOOKED_AT)
    else:
        with path.open("rb") as file:
            data = file.read(2 * _LOOKED_AT)
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    text = data.decode("utf-8", "replace")
    # A letter of the last line may be cut.
    return text if text.count("\ufffd") <= 3 else data.decode("gb18030", "replace")


def translated_beside(path: Path) -> bool:
    """Whether a Russian translation stands beside the Chinese in the book: a character becomes about three letters."""
    try:
        found = _amounts([_sample(path)])
    except (OSError, ValueError, RuntimeError, NotImplementedError, EOFError, zipfile.BadZipFile, zlib.error):
        return False
    return found["han"] >= _BESIDE and found["cyrillic"] >= found["han"]
