"""Which language a book is in, told before the first paid request: the program translates from Chinese, and Japanese has Chinese characters too."""

import re
from collections.abc import Iterable

from .markup import HAN

_KANA = re.compile("[\u3041-\u3096\u30a1-\u30fa]")
_HANGUL = re.compile("[\uac00-\ud7a3]")
_CYRILLIC, _LATIN = re.compile("[А-Яа-яЁё]"), re.compile("[A-Za-z]")
# Names and cries in kana are common in Chinese novels about Japan; so many of them are the language itself.
_ENOUGH, _SHARE = 10, 0.25
_LOOKED_AT = 200_000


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
