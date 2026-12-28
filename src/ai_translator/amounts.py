"""Amounts that Russian joins to another word or states in its own way: 三层 as «двухэтажный», 一米八 as «метр шестьдесят»."""

import re

from .numerals import NUMBER, _integer
from .sentence_numbers import russian_numbers

_ONES = {1: "одно", 2: "двух|дву", 3: "тр[её]х", 4: "четыр[её]х", 5: "пяти", 6: "шести", 7: "семи", 8: "восьми", 9: "девяти", 10: "десяти", 11: "одиннадцати",
         12: "двенадцати", 13: "тринадцати", 14: "четырнадцати", 15: "пятнадцати", 16: "шестнадцати", 17: "семнадцати", 18: "восемнадцати", 19: "девятнадцати"}
_TENS = {20: "двадцати", 30: "тридцати", 40: "сорока", 50: "пятидесяти", 60: "шестидесяти", 70: "семидесяти", 80: "восьмидесяти", 90: "девяносто", 100: "сто"}
_COUNTS = {**_ONES, **_TENS, **{tens + one: f"{stem}(?:{part})" for tens, stem in _TENS.items() if tens < 100 for one, part in _ONES.items() if one < 10}}
# The measure in the original, what the Russian adjective is made of, and any other way to speak of it.
_JOINED = (("层楼?|层高", "этажн", "этаж|ярус"), ("岁|周岁", "летн", "лет|год"), ("天|日", "дневн|суточн", "дн|ден|сут"), ("个?(?:星期|周)", "недельн", "недел"),
           ("个月", "месячн", "месяц"), ("个?(?:小时|钟头)", "часов", "час"), ("分钟", "минутн", "минут"), ("米", "метров", "метр"), ("公里", "километров", "километр|верст"),
           ("吨", "тонн", "тонн"), ("年", "летн", "лет|год"))
_HEIGHT = re.compile("([一二两])米([一二三四五六七八九])([零一二三四五六七八九]?)(?![一二三四五六七八九十百千万米分厘])")
_METRES = re.compile(r"(?<!\w)(?:(один|два)\s+)?метр(?:а|ов)?\s+(?=\w)(?!в|на|от|до|с(?!\w))", re.IGNORECASE)
_SHARE = re.compile(rf"百分之({NUMBER})(?![点.几多]|{NUMBER})")
_PERCENT = re.compile(r"(?<!\w)((?:[\w,.-]+\s+){0,3}?[\w,.]+)\s*(?:процент\w*|%)", re.IGNORECASE)
_ABOUT = re.compile("(?<![一二两三四五六七八九十百千万第])([一两二三四五六七八])([二三四五六七八九])(?=[天日年月个岁人次步里杯碗只条张位名])(?!年代)")
_ABOUT_SAID = re.compile(r"(?<!\w)([а-яё]+)(?:[-–—]|\s+или\s+|,\s+)([а-яё]+)(?=\s+[а-яё]{3})", re.IGNORECASE)
_PREGNANT = re.compile(rf"(?:怀孕|身孕|有孕|怀胎)[^，。]{{0,3}}?({NUMBER})个多?月")
_MONTH_OF = re.compile(r"на\s+(\w+(?:-м)?)\s+месяце", re.IGNORECASE)


_ADJECTIVES = [(re.compile(f"({NUMBER})(?:{unit})"), re.compile(rf"(?<!\w)([а-яё]+?)(?:{ending})\w*", re.IGNORECASE), other)
               for unit, ending, other in _JOINED]
_PREFIXES = [(value, re.compile(stem, re.IGNORECASE)) for value, stem in _COUNTS.items()]


def _values(text: str) -> set[float]:
    return {value for value, _ in russian_numbers(text)}


def _adjective(source: str, translation: str) -> tuple[str, str] | None:
    """三层 and «двухэтажный», when nothing else in the paragraph is measured so."""
    for unit, adjective, other in _ADJECTIVES:
        if len(counted := unit.findall(source)) != 1 or (wanted := _integer(counted[0])) is None or wanted not in _COUNTS \
                or len(said := list(adjective.finditer(translation))) != 1:
            continue
        value = next((value for value, stem in _PREFIXES if stem.fullmatch(said[0][1])), None)
        # 三四天 is no thirty-four, and «три дня» beside «двухдневный» leaves nothing to tell.
        if value is None or value == wanted or re.fullmatch("[一两二三四五六七八九]{2,}", counted[0]) or wanted in _values(translation) \
                or re.search(rf"(?<!\w)(?:{other})", translation, re.IGNORECASE):
            continue
        found = unit.search(source)
        assert found is not None
        return found[0], said[0][0]
    return None


def _height(source: str, translation: str) -> tuple[str, str] | None:
    tall = list(_HEIGHT.finditer(source))
    if len(tall) != 1 or (said := _METRES.search(translation)) is None:
        return None
    metres, tens, ones = (_integer(part) if part else 0 for part in tall[0].groups())
    rest = russian_numbers(translation[said.end():said.end() + 40])
    if not rest or (metres or 1) != (2 if (said[1] or "").casefold() == "два" else 1):
        return None
    value = rest[0][0]
    wanted = (tens or 0) * 10 + (ones or 0)
    if 10 <= value < 100 and value != wanted:
        return tall[0][0], " ".join(translation[said.start():said.end() + 24].split()[:4]).strip(" .,;!?")
    return None


def _share(source: str, translation: str) -> tuple[str, str] | None:
    if len(shares := _SHARE.findall(source)) != 1 or len(said := _PERCENT.findall(translation)) != 1:
        return None
    wanted, values = _integer(shares[0]), _values(said[0])
    if wanted is None or not values or wanted in _values(translation) or any(value != int(value) for value in values):
        return None
    return f"百分之{shares[0]}", f"{' '.join(said[0].split()[-2:])} %"


def _about(source: str, translation: str) -> tuple[str, str] | None:
    """两三天 and «пять-шесть дней»."""
    if len(pairs := list(_ABOUT.finditer(source))) != 1:
        return None
    first, second = (_integer(sign) for sign in pairs[0].groups())
    if first is None or second is None or second != first + 1:
        return None
    for said in _ABOUT_SAID.finditer(translation):
        one, two = _values(said[1]), _values(said[2])
        if len(one) == len(two) == 1 and max(two) == max(one) + 1 and not {first, second} & (one | two):
            return pairs[0][0], said[0]
    return None


def _pregnancy(source: str, translation: str) -> tuple[str, str] | None:
    if (month := _PREGNANT.search(source)) is None or (said := _MONTH_OF.search(translation)) is None or (wanted := _integer(month[1])) is None:
        return None
    # Three full months are the fourth month.
    values = _values(said[1].removesuffix("-м"))
    return (month[0], said[0]) if values and not values & {wanted, wanted + 1} else None


def amount_doubt(source: str, translation: str) -> tuple[str, str] | None:
    """The amount of the simplified ``source`` and what stands for it in the translation, if they differ."""
    for look in (_adjective, _height, _share, _about, _pregnancy):
        if (found := look(source, translation)) is not None:
            return found
    return None
